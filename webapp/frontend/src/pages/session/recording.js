/**
 * The recording, as a GM's pages see it (TABLE-4, TB-008, IS-323; lane 5, #731).
 *
 * Two places start and stop it (D35): the bar in Table mode, where the GM is,
 * and the full panel on the session page, where there is room for who is
 * speaking. Both read the same stream and say the same words, so they are one
 * hook and one set of sentences, here.
 *
 * **Three connection states, not two (#377).** "We asked and the answer was
 * no" and "we could not ask" are different facts. `live` is the last thing the
 * server actually said — null until it says anything — and a failed read never
 * overwrites it; it only marks the connection lost. Where nothing has ever
 * been read the page says it does not know rather than "Not recording", which
 * would invite a second Start over a recording already running.
 *
 * **The status is per Discord server, not per session.** The payload names
 * the session it belongs to, so a recording of another one — this campaign's
 * or another sharing the server — is `other`, named by the server (D120's
 * sibling, SE-033), and Start is refused rather than offered.
 *
 * **D123.** A confirmed session may be recorded only from the campaign's
 * start window before its confirmed time. The page works out when that is and
 * holds Start until then; if the server refuses anyway (a clock that
 * disagrees, a window changed in another tab), its sentence is what is shown.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { completeSession, startRecording, stopRecording } from "../../api/sessions.js";
import { startBreak } from "../../api/screens.js";
import { subscribeRecording } from "./recordingStream.js";
import { slotName, slotTime } from "./sessionText.js";

/** A track this far behind the session's clock is falling behind (#327). */
const LAG_SLACK_S = 60;
/** …judged only once the recording has run long enough to mean anything. */
const LAG_AFTER_S = 120;

/** The statuses a recording may start from (D10). */
export const RECORDABLE = new Set(["confirmed", "in_progress"]);

/**
 * The live recording status for one session: a `/record/live` read, then the
 * `/record/stream` SSE, reconnecting every two seconds when it drops.
 *
 * `onFlip` is called when the recording starts or stops under the page — a
 * Start in another tab, or Discord's `/record start` — so the page can re-read
 * the session, which D116 has just moved on.
 */
export function useRecording(sessionId, { on = true, onFlip } = {}) {
  const [heard, setHeard] = useState({ id: null, live: null, at: null, lost: false });
  const flipRef = useRef(onFlip);
  const lastRef = useRef(null);

  useEffect(() => {
    flipRef.current = onFlip;
  });

  useEffect(() => {
    if (!on || !sessionId) return undefined;
    lastRef.current = null;
    // The stream itself is shared by every view of this session (#1247).
    return subscribeRecording(sessionId, {
      onLive: (live) => {
        const before = lastRef.current;
        lastRef.current = live;
        setHeard({ id: sessionId, live, at: Date.now(), lost: false });
        if (before && Boolean(before.active) !== Boolean(live?.active)) flipRef.current?.();
      },
      // A read we could not make says nothing about whether the bot is
      // recording: the last reading stays, marked as old.
      onLost: () =>
        setHeard((h) => (h.id === sessionId ? { ...h, lost: true } : { id: sessionId, live: null, at: null, lost: true })),
    });
  }, [on, sessionId]);

  const mine = heard.id === sessionId ? heard : { live: null, at: null, lost: false };
  return describe(mine.live, sessionId, mine.at, mine.lost);
}

/**
 * What a reading means for this session. Pure, so the words can be tested
 * without a stream.
 */
export function describe(live, sessionId, at = null, lost = false) {
  const known = live != null;
  const active = live?.active === true;
  // A payload with no session id is an older bot; read it as this session,
  // which is what the recording page always assumed — unless it is a test of
  // the bot (D124), which carries `test_id` instead and is never a session.
  const isTest = active && live.test_id != null;
  const isLive =
    active && !isTest && (live.session_id == null || String(live.session_id) === String(sessionId));
  const other = active && !isLive ? (live.other ?? { title: live.session_title ?? null }) : null;
  const elapsed = isLive ? Number(live.elapsed_seconds ?? 0) : 0;
  const speakers = isLive ? (live.speakers ?? []) : [];
  const waiting = isLive ? (live.uncaptured_members ?? []) : [];
  // Every track is placed against one session clock and padded through
  // silence, so each stays level with the elapsed time; one that does not is
  // falling behind (#327, #320).
  const lagging =
    elapsed > LAG_AFTER_S
      ? speakers.filter((s) => typeof s.track_seconds === "number" && s.track_seconds < elapsed - LAG_SLACK_S)
      : [];
  return {
    known,
    lost,
    lastGoodAt: at,
    isLive,
    other,
    here: isLive ? (live.here ?? null) : null,
    // When the recording began, on this device's clock: the reading's own
    // arrival less what it said had elapsed, so the clock ticks between
    // readings rather than jumping every two seconds.
    since: isLive && at != null ? at - elapsed * 1000 : null,
    elapsed,
    speakers,
    waiting,
    lagging,
    // D171: the bot records even when nobody could be told, and says so with
    // `announced_in: null` — strictly, not merely absent, since a bot from
    // before this only ever sent "channel" or "voice_chat" and an even older
    // one sends neither key at all, and both of those mean "no news either way".
    unannounced: isLive && live.announced_in === null,
    // The bot's check of the last minute's audio (#1492): most of what
    // arrived couldn't be decoded, so what is being saved isn't speech. Absent
    // from an older bot, and absent means no news, not a clean bill.
    garbled: isLive && live.audio_health?.damaged === true,
    // The bot hears the table but can't write the audio to disk (#1614).
    notSaving: isLive && live.not_saving === true,
    // The bot lost the voice channel and is on its way back in (#1614, D411).
    reconnecting: isLive && live.reconnecting === true,
  };
}

/* ── The words ─────────────────────────────────────────────────────────── */

const possessive = (name) => `${name}’s`;

/**
 * "The bot is recording Session 9 for Tomás’s campaign" (SE-033). The server
 * names it (`other`); whatever it could not find is left out rather than
 * guessed. The same campaign says so, rather than naming the reader's own.
 */
export function otherSentence(other, campaignName = null) {
  // "Dana is testing the bot for The Amberwake Accord" (D124): a test is not
  // a session, so it has no number or title to name.
  if (other?.test) {
    const who = other.test.started_by || "Someone";
    const forWhat = other.test.campaign_name;
    if (forWhat && campaignName && forWhat === campaignName) return `${who} is testing the bot for this campaign`;
    return forWhat ? `${who} is testing the bot for ${forWhat}` : `${who} is testing the bot`;
  }
  const which = other?.number != null ? `Session ${other.number}` : other?.title || "another session";
  if (other?.campaign_name && campaignName && other.campaign_name === campaignName) {
    return `The bot is recording ${which} of this campaign`;
  }
  if (other?.owner_name) return `The bot is recording ${which} for ${possessive(other.owner_name)} campaign`;
  if (other?.campaign_name) return `The bot is recording ${which} for ${other.campaign_name}`;
  return `The bot is recording ${which}`;
}

/**
 * "4 of 5 here" (D120): only when the server said so, which it does only while
 * this session is recording and a player has a linked Discord account. Never
 * "0 of 5" for want of data.
 */
export function hereLine(here) {
  if (!here || !Number(here.players_total)) return null;
  return `${here.players_present} of ${here.players_total} here`;
}

/**
 * When recording opens for this session (D123), or null if it is open now or
 * the page cannot tell. A session being played can always record; a confirmed
 * one from the campaign's window before its confirmed time. Without the
 * campaign nothing is held on a guess — the server still decides.
 */
export function opensAt(session, campaign, now = Date.now()) {
  if (!session || session.status !== "confirmed" || !session.confirmed_time || !campaign) return null;
  const minutes = Number(campaign.recording_start_window_minutes ?? 30);
  const opens = Date.parse(session.confirmed_time) - minutes * 60_000;
  return Number.isFinite(opens) && opens > now ? opens : null;
}

/** Re-render once `at` (ms) has passed, so a Start held for the window lets go on time. */
export function useWhenPassed(at) {
  const [, setTick] = useState(0);
  useEffect(() => {
    if (at == null) return undefined;
    const wait = Math.max(0, at - Date.now()) + 250;
    // setTimeout's ceiling is ~24.8 days; a window further off re-checks then.
    const timer = setTimeout(() => setTick((n) => n + 1), Math.min(wait, 2 ** 31 - 1));
    return () => clearTimeout(timer);
  }, [at]);
}

/** "6:30 PM CDT" today; "Sat, Sep 26, 6:30 PM" on another day. */
export function whenWord(ms, now = Date.now()) {
  const at = new Date(ms);
  const today = new Date(now);
  return at.toDateString() === today.toDateString() ? slotTime(at.toISOString()) : slotName(at.toISOString());
}

/** "Recording opens at 6:30 PM CDT." */
export const opensSentence = (ms, now) => `Recording opens at ${whenWord(ms, now)}.`;

/** "41m of speech" — a speaker's share of the recording so far. */
export function speech(seconds) {
  const s = Math.max(0, Math.floor(Number(seconds) || 0));
  if (s < 60) return `${s}s of speech`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m of speech`;
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m of speech`;
}

/** "40 seconds", "3 minutes": roughly how far behind a track is. */
export function behindBy(seconds) {
  const s = Math.max(0, Math.round(Number(seconds) || 0));
  if (s < 90) return `${Math.max(10, Math.round(s / 10) * 10)} seconds`;
  return `${Math.round(s / 60)} minutes`;
}

/** "Marcus’s track", "Marcus’s and Ines’s tracks". */
export function tracksOf(speakers) {
  const names = speakers.map((s) => possessive(s.display_name || "Someone"));
  if (names.length === 1) return `${names[0]} track`;
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]} tracks`;
}

/** "less than 1 minute ago", "2 minutes ago": whole minutes, so a live region is not re-read every second. */
export function minutesAgo(ms, now = Date.now()) {
  const m = Math.floor(Math.max(0, now - ms) / 60_000);
  if (m < 1) return "less than 1 minute ago";
  return m === 1 ? "1 minute ago" : `${m} minutes ago`;
}

/** "The bot could not be reached", as opposed to a refusal worth reading as it is. */
const unreachable = (e) => e?.status === 503 && /^Wayside Table couldn't reach the bot/.test(e?.message ?? "");

/** What went wrong with a Start, in the drawing's words (SE-039). */
export function startProblem(e) {
  const title = "The bot didn’t start recording";
  if (e?.status == null) {
    return { title, text: "This page couldn’t reach Wayside Table. Nothing is being recorded.", retry: true };
  }
  if (unreachable(e)) return { title, text: "The bot didn’t answer. Nothing is being recorded.", retry: true };
  // D123's refusal, D10's, "not connected to a Discord server", the bot's own
  // reason: the server's sentence is the one to read.
  return { title, text: e.message || "Nothing is being recorded.", retry: e.status >= 500 };
}

/** …and with a Stop. */
export function stopProblem(e) {
  const title = "The bot didn’t stop recording";
  if (e?.status == null) {
    return { title, text: "This page couldn’t reach Wayside Table. The bot may still be recording.", retry: true };
  }
  if (unreachable(e)) return { title, text: "The bot didn’t answer. It may still be recording.", retry: true };
  return { title, text: e.message || "It may still be recording.", retry: true };
}

/**
 * Start and Stop, and what went wrong with either. `onChanged` is told when
 * the session has moved on under it: a start makes it in progress (D116), and
 * a stop that ends the session marks it played. `onPaused` is told when a stop
 * for a break has also told the shared screen (#1555).
 */
export function useRecordingActions(sessionId, { onChanged, onPaused } = {}) {
  const [busy, setBusy] = useState(null);
  const [problem, setProblem] = useState(null);
  const changedRef = useRef(onChanged);
  const pausedRef = useRef(onPaused);
  useEffect(() => {
    changedRef.current = onChanged;
    pausedRef.current = onPaused;
  });

  const start = useCallback(async () => {
    setBusy("start");
    setProblem(null);
    try {
      const result = await startRecording(sessionId);
      changedRef.current?.(result);
    } catch (e) {
      const p = startProblem(e);
      setProblem({ ...p, retry: p.retry ? "start" : null });
    } finally {
      setBusy(null);
    }
  }, [sessionId]);

  const finish = useCallback(async () => {
    setBusy("stop");
    setProblem(null);
    try {
      await completeSession(sessionId);
      changedRef.current?.();
    } catch {
      setProblem({
        title: "The recording stopped, but the session is still open",
        text: "Wayside Table hasn’t marked it played.",
        retry: "finish",
      });
    } finally {
      setBusy(null);
    }
  }, [sessionId]);

  const stop = useCallback(
    async ({ end = false, pause = false } = {}) => {
      setBusy("stop");
      setProblem(null);
      try {
        await stopRecording(sessionId);
      } catch (e) {
        const p = stopProblem(e);
        setProblem({ ...p, retry: p.retry ? (end ? "stop-end" : pause ? "stop-pause" : "stop") : null });
        setBusy(null);
        return;
      }
      if (pause) {
        // Only the shared screen hears of this, so a failure stops nothing: the
        // table bar still offers the break.
        await startBreak(sessionId).then(
          () => pausedRef.current?.(),
          () => {},
        );
      }
      if (end) {
        try {
          await completeSession(sessionId);
        } catch {
          setProblem({
            title: "The recording stopped, but the session is still open",
            text: "Wayside Table hasn’t marked it played.",
            retry: "finish",
          });
          setBusy(null);
          changedRef.current?.();
          return;
        }
      }
      setBusy(null);
      changedRef.current?.();
    },
    [sessionId],
  );

  const retry = useCallback(() => {
    const what = problem?.retry;
    if (what === "start") start();
    else if (what === "stop") stop();
    else if (what === "stop-end") stop({ end: true });
    else if (what === "stop-pause") stop({ pause: true });
    else if (what === "finish") finish();
  }, [problem, start, stop, finish]);

  return { busy, problem, start, stop, retry, dismiss: () => setProblem(null) };
}
