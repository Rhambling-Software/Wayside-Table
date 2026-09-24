/**
 * RecordingPanel — the live recording controls and status for one session (#386).
 *
 * This used to be a whole separate page (`RecordingDashboard`, at
 * `/sessions/:id/recording`). Running a live session therefore meant keeping
 * two screens open that both claimed to describe the same recording, disagreed
 * about what to call the same toggle, and offered different halves of the same
 * job. Worse, the link to the second screen only appeared once a session left
 * `proposed`, so the one moment a GM most wants to test the recording — before
 * committing to a date — was the one moment the controls were unreachable.
 *
 * So the live half moved here, onto the session page, and the old address
 * redirects to `#recording` on it. What lives here is everything that is true
 * *now*: is the bot recording, for how long, who is being captured, who is in
 * the voice channel and silent, and Start/Stop. Everything about the recording
 * *afterwards* — the transcript, the summary and its editing — stays in the
 * session page's own "Transcript & Summary" section, which is the only place
 * that content is editable and now the only place it appears at all.
 *
 * Three connection states, not two (#377). "We asked and the answer was no"
 * and "we could not ask" are different facts, and this panel's ancestor used
 * to render them identically: a failed `fetchRecordingLive` set
 * `{ active: false }`, so a dropped wifi link mid-session redrew the page as
 * "No active recording", with a Start button, while the bot was still
 * recording in Discord. A GM reading that has every reason to hit Start and
 * begin a second capture.
 *
 * So `live` holds the last thing the server actually said (null until it says
 * anything), and `connection` says whether we are still hearing from it. A
 * failed read never overwrites the last known state; it raises "Connection
 * lost, retrying…" over it, with how long ago that state was true. Any
 * successful read or SSE event clears it. Where nothing has ever been read the
 * panel says "Unknown" rather than guessing at "Idle".
 *
 * One thing the standalone page could take for granted and this cannot: the
 * live status is **per Discord guild, not per session**. On a page a GM opened
 * on purpose, "a recording is running" could be read as "this one". Sitting on
 * every session of a campaign, it cannot — tonight's recording would otherwise
 * light up last March's session page as "Recording in progress". The payload
 * carries the `session_id` it belongs to, so a recording of some other session
 * is reported as exactly that, and Start is refused rather than offered.
 *
 * GM-only, because the endpoints behind it are: `/record/live`, `/record/stream`
 * and both controls all resolve through `get_session_for_gm`, so mounting this
 * for a player would buy them a permanent "Connection lost".
 */

import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router";
import {
  completeSession,
  fetchRecordingLive,
  startRecording,
  stopRecording,
} from "../api/sessions.js";
import { formatElapsed, useElapsed } from "./ElapsedTimer.jsx";

/** A recording clock: "42:07", or "1:02:07" once it passes the hour. */
function fmtDuration(totalSeconds) {
  const total = Math.max(0, Math.floor(totalSeconds || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const mm = String(m).padStart(2, "0");
  const ss = String(s).padStart(2, "0");
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

/**
 * "Connection lost, retrying…", with how stale what is on screen has become.
 * `since` is when the last good reading arrived, or null if there has never
 * been one — the clock is the point, so a GM can tell a two-second blip from a
 * panel that has been lying to them for ten minutes.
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

/*
 * `anchorId` is the id its section carries, "recording" by default, so the old
 * address (SH-007) lands on it. The new session page mounts it inside its own
 * `## Recording` section, which carries that id itself (#730), and passes
 * null so the page does not have two elements answering to one fragment.
 */
export default function RecordingPanel({
  session,
  isGm,
  campaign,
  onSessionChange,
  anchorId = "recording",
}) {
  const sessionId = session?.id;
  const { hash } = useLocation();

  // The last thing the server actually said about the recording. Never written
  // from a failure — see the header note (#377).
  const [live, setLive] = useState(null);
  // "connecting" until the first answer, then "ok" / "lost".
  const [connection, setConnection] = useState("connecting");
  const [lastGoodAt, setLastGoodAt] = useState(null); // ms, or null
  const [actionBusy, setActionBusy] = useState(null); // "start" | "stop"
  const [actionError, setActionError] = useState(null);
  const [endSessionOnStop, setEndSessionOnStop] = useState(false);

  const eventSourceRef = useRef(null);
  const reconnectTimerRef = useRef(null);
  const liveRef = useRef(null);
  // Held in a ref, not a dependency: the session page passes a fresh closure on
  // every render, and depending on it would tear the EventSource down and
  // rebuild it each time.
  const onSessionChangeRef = useRef(onSessionChange);

  useEffect(() => {
    onSessionChangeRef.current = onSessionChange;
  });

  useEffect(() => {
    liveRef.current = live;
  }, [live]);

  // Load the latest live status, then subscribe for push updates.
  useEffect(() => {
    if (!isGm || !sessionId) return undefined;
    let cancelled = false;

    const applyLiveUpdate = (nextLive) => {
      const previousLive = liveRef.current;
      setLive(nextLive);
      setConnection("ok");
      setLastGoodAt(Date.now());

      const previousActive = previousLive?.active === true;
      const nextActive = nextLive?.active === true;
      if (previousLive && previousActive !== nextActive) {
        onSessionChangeRef.current?.();
      }
    };

    const loadLive = () =>
      fetchRecordingLive(sessionId)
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

      const source = new EventSource(`/api/sessions/${sessionId}/record/stream`);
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
  }, [isGm, sessionId]);

  // `/sessions/:id#recording` is the address the old recording page now
  // redirects to, and the one the shelf links to mid-session, so it has to
  // actually land on the panel. jsdom has no scrollIntoView, hence the guard.
  useEffect(() => {
    if (!isGm || hash !== "#recording") return;
    document.getElementById("recording")?.scrollIntoView?.({ block: "start" });
  }, [hash, isGm]);

  if (!isGm || !session) return null;

  const handleStart = async () => {
    setActionBusy("start");
    setActionError(null);
    try {
      await startRecording(sessionId);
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
      await stopRecording(sessionId);
      if (endSessionOnStop) {
        await completeSession(sessionId);
      }
      onSessionChangeRef.current?.();
    } catch (e) {
      setActionError(e.message);
    } finally {
      setActionBusy(null);
    }
  };

  // Has the server ever told us either way? Without this, "we have not heard"
  // renders as "not recording" (#377).
  const stateKnown = live !== null;
  const connectionLost = connection === "lost";
  const anyRecording = live?.active === true;
  // A payload with no session id is an older bot; read it as this session,
  // which is what the standalone page always assumed.
  const isLive =
    anyRecording &&
    (live.session_id == null || String(live.session_id) === String(sessionId));
  // Active, but capturing a different session in the same Discord server.
  const otherSessionLive = anyRecording && !isLive;
  const otherSessionTitle =
    live?.session_title && live.session_title !== "Unknown Session"
      ? live.session_title
      : "another session";

  const speakers = isLive ? live.speakers ?? [] : [];
  const uncapturedMembers = isLive ? live.uncaptured_members ?? [] : [];
  // Live capture tripwire (#327). Every track is placed against one session
  // wall clock and padded through silence, so track_seconds must stay level
  // with elapsed_seconds for everyone. When per-speaker tracks lost their
  // shared clock (#320), this pair diverged on screen for months with nothing
  // comparing them. Tolerate a minute of slack for jitter and rounding, and
  // only judge once there is enough elapsed time for the ratio to mean anything.
  const laggingSpeakers = isLive && (live.elapsed_seconds ?? 0) > 120
    ? speakers.filter(
        (s) =>
          typeof s.track_seconds === "number" &&
          s.track_seconds < live.elapsed_seconds - 60,
      )
    : [];

  // The one precondition we can check before asking. It mirrors the backend's
  // own 400 on `/record/start`, so the button says why instead of failing on
  // click. `campaign` is null when the page could not load it — unknown is not
  // "missing", so nothing is disabled on a guess.
  const noDiscordServer = !!campaign && !campaign.guild_id;
  const startDisabledReason = noDiscordServer
    ? "This campaign is not connected to a Discord server, so there is nothing for the bot to join. Connect it on the campaign page first."
    : otherSessionLive
      ? `The bot is already recording ${otherSessionTitle} in this campaign's Discord server. Stop that recording before starting one here.`
      : null;

  return (
    <section
      id={anchorId ?? undefined}
      className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4"
    >
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">Recording</h3>
        <span
          className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
            isLive
              ? "bg-red-100 text-red-800 dark:bg-red-900/50 dark:text-red-300"
              : "bg-gray-200 text-gray-600 dark:bg-gray-800 dark:text-gray-400"
          }`}
        >
          {isLive ? "Live" : stateKnown ? "Idle" : "Unknown"}
        </span>
      </div>

      <div className="flex items-center gap-3">
        {isLive ? (
          <span className="relative flex h-3 w-3">
            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-red-400 opacity-75" />
            <span className="relative inline-flex rounded-full h-3 w-3 bg-red-500" />
          </span>
        ) : (
          <span className="h-3 w-3 rounded-full bg-gray-400 dark:bg-gray-600" />
        )}
        <p className="text-sm font-medium text-gray-900 dark:text-white">
          {isLive
            ? "Recording in progress"
            : stateKnown
              ? "No active recording"
              : "Recording status unknown"}
        </p>
      </div>

      {connectionLost && <ConnectionLostNote since={lastGoodAt} />}

      {otherSessionLive && (
        <div className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 dark:border-amber-700/60 dark:bg-amber-900/20">
          <p className="text-xs text-amber-800 dark:text-amber-300">
            <span className="font-medium">The bot is recording {otherSessionTitle}.</span>{" "}
            It is in this campaign&apos;s Discord server, but it is not this
            session — nothing captured now will be attached here.
          </p>
        </div>
      )}

      {isLive && (
        <>
          <div>
            <p className="text-xs text-gray-500 dark:text-gray-500 uppercase tracking-wide mb-0.5">
              Elapsed
            </p>
            <p className="text-2xl font-mono font-semibold tabular-nums">
              {fmtDuration(live.elapsed_seconds)}
            </p>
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
                  <li
                    key={s.user_id ?? i}
                    className="flex items-center justify-between gap-3 rounded-lg bg-gray-200/40 px-3 py-2 dark:bg-gray-800/60"
                  >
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
                  <li
                    key={m.user_id ?? i}
                    className="flex items-center justify-between gap-3 rounded-lg bg-gray-200/40 px-3 py-2 dark:bg-gray-800/60"
                  >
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
            <span className="text-xs text-gray-500 dark:text-gray-400">
              End session when stopping recording
            </span>
          </label>
        )}
        <div className="flex gap-2 flex-wrap">
          {!isLive && (
            <button
              onClick={handleStart}
              disabled={!!actionBusy || !!startDisabledReason}
              title={startDisabledReason ?? undefined}
              className="rounded-lg bg-red-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-red-600 disabled:opacity-50 transition"
            >
              {actionBusy === "start" ? "Starting…" : "▶ Start Recording"}
            </button>
          )}
          {isLive && (
            <button
              onClick={handleStop}
              disabled={!!actionBusy}
              className="rounded-lg bg-gray-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-gray-600 disabled:opacity-50 transition"
            >
              {actionBusy === "stop" ? "Stopping…" : "⏹ Stop Recording"}
            </button>
          )}
        </div>
      </div>

      {/* Why the button is off, on the page rather than in a tooltip. The old
          page hid the controls instead, which read as "recording is not
          possible here" and gave no way to find out why (#386). */}
      {!isLive && startDisabledReason && (
        <p className="text-xs text-amber-700 dark:text-amber-300">{startDisabledReason}</p>
      )}

      {!isLive && !startDisabledReason && stateKnown && (
        <p className="text-xs text-gray-500 dark:text-gray-600">
          Join a voice channel in Discord first, then click Start Recording.
        </p>
      )}

      {/* The reason the controls are here at all on a session with no date yet:
          #386 — the old page could not be reached before a session was
          confirmed, which is exactly when a GM wants to prove the bot works. */}
      {session.status === "proposed" && !isLive && (
        <p className="text-xs text-gray-500 dark:text-gray-600">
          This session has no confirmed time yet. You can still start a
          recording — it is the way to check the bot can hear the table before
          the night itself.
        </p>
      )}
    </section>
  );
}
