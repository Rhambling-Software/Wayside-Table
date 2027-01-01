/**
 * A played session, read one way (SESS-3, the Read tab; #730, lane 4).
 *
 * Pure, so the page, the frame's Contents and the tests all answer "is it
 * ready?", "who was there?" and "what is still to do?" the same way:
 *
 * - `transcriptState` — the one line above the summary, in nine states (the
 *   drawing's `transcriptState`). Every state that means the audio is gone
 *   reads as final, never as something to retry.
 * - `readLead` — "Mon, Sep 8, 8:00 PM CDT · ran 3h 42m · four of five there."
 * - `stillToDo` — the post-session checklist's unfinished rows, which the GM's
 *   Review tab counts ("3 to do"; D28: the checklist is the GM's).
 * - `readSections` — the headings the page draws, for the Contents.
 *
 * Every time is the reader's own, with its abbreviation (D17).
 */

import { whenText } from "../../utils/when.js";
import {
  HIGHLIGHTS,
  LOOT_AND_XP,
  NOTES,
  SHOWN_AT_THE_TABLE,
  WHAT_HAPPENED,
  WHO_WAS_THERE,
} from "../../vocabulary.js";
import { dayOfYear, slotDay, tableDayIfOther } from "./sessionText.js";

const DAY = 24 * 60 * 60 * 1000;

/* ── Small words ──────────────────────────────────────────────────────────── */

/** A member's first name, for "Approved by Dana". */
export const firstName = (member) => member?.display_name?.split(" ")[0] ?? null;

/** "3h 42m", "48m" — how long a recording ran. Null when nobody knows. */
export function ranFor(seconds) {
  if (seconds == null || !(seconds > 0)) return null;
  const minutes = Math.round(seconds / 60);
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  if (!h) return `${m}m`;
  return m ? `${h}h ${m}m` : `${h}h`;
}

/**
 * "2:41" — a place on the transcript's clock, hours and minutes, from the
 * `HH:MM:SS` the events and highlights carry (Q-14: the clock they already
 * have, not a wall time). Null for anything else.
 */
export function clockOf(stamp) {
  const m = /^(\d+):(\d{2})(?::(\d{2}))?$/.exec(String(stamp ?? "").trim());
  if (!m) return null;
  return `${Number(m[1])}:${m[2]}`;
}

/** "9:41 PM CDT" — a time of day in the reader's zone, with its abbreviation. */
export const timeOfDay = (iso) =>
  new Date(iso).toLocaleTimeString(undefined, {
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });

/**
 * "Tuesday, 12:40 AM CDT" this week; "September 9, 12:40 AM CDT" before it —
 * the reader's own (D17).
 */
export function lateWhen(iso, now = Date.now()) {
  const d = new Date(iso);
  const recent = now - d.getTime() >= 0 && now - d.getTime() < 6 * DAY;
  const day = recent ? d.toLocaleDateString(undefined, { weekday: "long" }) : dayOfYear(iso);
  return `${day}, ${timeOfDay(iso)}`;
}

/** "Sunday" this week, "September 14" before it: the day something happened. */
export function whichDay(iso, now = Date.now()) {
  const age = now - Date.parse(iso);
  if (age >= 0 && age < 6 * DAY) {
    return new Date(iso).toLocaleDateString(undefined, { weekday: "long" });
  }
  return dayOfYear(iso);
}

/* ── Who was there ────────────────────────────────────────────────────────── */

/**
 * Whether anybody took attendance. `attended` is false for a member nobody
 * marked, and a played session always had somebody there — so a session with
 * nobody marked as there is one whose attendance was never taken, and the page
 * must not call everybody "not there".
 */
export const attendanceTaken = (rows) => (rows ?? []).some((r) => r.attended);

/**
 * The members, each marked with whether attendance has them there — the
 * roster's rows (who they are, who they play, with whose pronouns), with
 * `GET …/attendance`'s one fact added.
 */
export function attendanceRoster(members, attendance) {
  const marks = new Map((attendance ?? []).map((r) => [r.user_id, r.attended]));
  return (members ?? []).map((m) => ({ ...m, attended: Boolean(marks.get(m.user_id)) }));
}

/** "four of five there" — the players; the GM ran it. Null when not taken. */
export function thereWords(rows) {
  if (!attendanceTaken(rows)) return null;
  const players = rows.filter((r) => r.role !== "gm");
  const there = players.filter((r) => r.attended).length;
  if (!players.length) return null;
  if (there === players.length) {
    return players.length === 1 ? "the one player there" : `all ${players.length} there`;
  }
  return `${there} of ${players.length} there`;
}

/**
 * The lead: "Mon, Sep 8, 8:00 PM CDT · ran 3h 42m · four of five there." —
 * the reader's own time (D17), and the table's day beside it only when that is
 * another day. "ran" only when the recording's length is known, "there" only
 * once attendance has been taken (and read).
 */
export function readLead(session, attendance) {
  const at = session.confirmed_time;
  const theirs = at ? tableDayIfOther(at, session.campaign_timezone) : null;
  const parts = [
    at ? `${whenText(at)}${theirs ? ` (${theirs} for the table)` : ""}` : null,
    ranFor(session.recorded_seconds) && `ran ${ranFor(session.recorded_seconds)}`,
    attendance ? thereWords(attendance) : null,
  ].filter(Boolean);
  return parts.length ? `${parts.join(" · ")}.` : null;
}

/* ── Is it ready? The nine states ─────────────────────────────────────────── */

/** "Queued behind two other sessions — about 25 minutes" (from `processing_wait`). */
export function queuedWords(wait) {
  const position = Number(wait?.position) || 0;
  const seconds = Number(wait?.estimated_seconds) || 0;
  const ahead = position - 1;
  const where =
    ahead > 0
      ? `Queued behind ${ahead} other ${ahead === 1 ? "session" : "sessions"}`
      : "Next in the queue";
  if (seconds >= 90) return `${where}, about ${Math.round(seconds / 60)} minutes`;
  if (seconds > 0) return `${where}, about 1 minute`;
  return where;
}

/**
 * A room recording (#1541) that has been transcribed into voices and is
 * waiting for the GM to name them: no summary until they do.
 */
export const waitingForVoices = (session) =>
  session.recording_source === "room" &&
  session.audio_processing_status === "ready" &&
  !session.voices_named_at &&
  !(session.summary ?? "").trim();

/** A sentence that ends as one, whatever the server's text ended with. */
const sentence = (text) => {
  const t = String(text ?? "").trim();
  if (!t) return "";
  return /[.!?]$/.test(t) ? t : `${t}.`;
};

/**
 * Which of the nine states a played session is in, and what it says — or null
 * when there is nothing to say (nothing recorded, and no summary).
 *
 * `{ key, look, icon, title, body, busy? }`. `look` is the colour family —
 * `ready`, `processing`, `failed` or `gone` — which the words always say as
 * well. The GM gets two states a player does not: "Ready for you to look over"
 * (a player reads the summary as soon as it is done, D96, and is not the one
 * who approves it), and the failure's own advice.
 *
 * The order is the recording's life: working, failed, then approved and in the
 * bin, then deleted. "Ready" is an approved summary whose recording is still
 * kept, or was never there.
 */
export function transcriptState(session, { isGm, members = [], now = Date.now(), ai = true }) {
  const status = session.audio_processing_status;
  // Nobody can try again while AI features are off (#1857).
  if (!ai && status === "failed") return null;
  const gm = members.find((m) => m.role === "gm");
  const gmName = firstName(gm) ?? "The GM";
  const approver =
    firstName(members.find((m) => m.user_id === session.content_approved_by_id)) ?? gmName;
  const approved = Boolean(session.content_approved_at);
  const summary = Boolean((session.summary ?? "").trim());
  const deletionDay = session.audio_permanent_deletion_at
    ? slotDay(session.audio_permanent_deletion_at)
    : null;
  const error = sentence(session.audio_processing_error);

  if (status === "processing") {
    if (session.processing_wait?.unanswered) {
      return {
        key: "queued",
        look: "processing",
        icon: "spin",
        title: "Waiting for the transcription server",
        body: "It isn’t answering, so it may be off or restarting. The recording is safe, and Wayside Table keeps trying for a day. You don’t need to try again.",
      };
    }
    if (session.processing_wait) {
      return {
        key: "queued",
        look: "processing",
        icon: "spin",
        title: "Waiting its turn",
        body: `${queuedWords(session.processing_wait)}. Nothing is stuck, and you don’t need to try again.`,
      };
    }
    // After the voices are named only the summary is left to write.
    const summarising = Boolean(session.voices_named_at);
    return {
      key: "working",
      look: "processing",
      icon: null,
      title: "Still working",
      busy: {
        text: summarising ? "Writing the summary" : "Transcribing and summarizing",
        since: Date.parse(session.audio_processing_started_at ?? session.updated_at) || null,
        usually: "a 3-hour session usually takes 2 to 5 minutes",
      },
      body: "You can leave this page.",
    };
  }

  if (status === "failed") {
    return {
      key: "failed",
      look: "failed",
      icon: "warning",
      title: "Wayside Table couldn’t transcribe the recording",
      body: isGm
        ? `${error ? `${error} ` : ""}The recording is safe; try again, or ask an admin to look at the transcriber.`
        : `${error ? `${error} ` : ""}${gmName} can try again.`,
    };
  }

  if (session.pre_timeline_fix) {
    return {
      key: "prefix",
      look: "gone",
      icon: "lock",
      title: "Recorded before a timeline fix",
      body: "Some lines may be slightly out of order. The audio is deleted, so Wayside Table can’t transcribe it again.",
    };
  }

  const until = deletionDay
    ? `deleted permanently on ${deletionDay}`
    : "to be deleted permanently";

  if (status === "trashed" && !summary && session.audio_processing_error) {
    return {
      key: "trashFailed",
      look: "failed",
      icon: "warning",
      title: "Wayside Table couldn’t transcribe it. The recording is in the trash",
      body: `It’s ${until}, and it’s the only copy of what was said. An admin can restore it before then.`,
    };
  }

  // A recording from one microphone (#1541): the summary waits for the voices
  // to be named (D394). A player is told nothing of it, as today.
  if (isGm && waitingForVoices(session)) {
    return {
      key: "naming",
      look: "processing",
      icon: "edit",
      title: `Waiting for ${gmName} to name the voices`,
      body: `${
        session.transcript_updated_at ? `Transcribed ${lateWhen(session.transcript_updated_at, now)}. ` : ""
      }Wayside Table writes the summary once the voices are named.`,
    };
  }

  // The GM's own state, whatever the recording is doing: a summary nobody has
  // approved. L2 (#730): the sentence says what is true — players already read
  // it; approving is what reaches Discord and the highlights.
  if (isGm && !approved && (summary || status === "ready")) {
    const when = session.transcript_updated_at
      ? `Transcribed and summarized ${lateWhen(session.transcript_updated_at, now)}. `
      : "";
    return {
      key: "review",
      look: "processing",
      icon: "edit",
      title: "Ready for you to look over",
      body: `${when}Players can read it now; approving posts it to Discord and publishes the highlights.`,
    };
  }

  if (status === "trashed") {
    if (approved) {
      return {
        key: "trash",
        look: "ready",
        icon: "good",
        title: "Approved. The recording is in the trash",
        body: `Approved by ${approver} on ${whichDay(session.content_approved_at, now)}. The audio is ${until}; an admin can restore it before then.`,
      };
    }
    return {
      key: "binned",
      look: "ready",
      icon: "clock",
      title: "The recording is in the trash",
      body: `It’s ${until}. An admin can restore it before then.`,
    };
  }

  if (status === "approved") {
    const days = session.audio_retention_days;
    const on = session.audio_deleted_at ? `on ${dayOfYear(session.audio_deleted_at)}` : null;
    const why = days ? `after the ${days} days this campaign keeps recordings` : null;
    const deleted =
      on && why ? `Deleted ${on}, ${why}. ` : on ? `Deleted ${on}. ` : why ? `Deleted ${why}. ` : "";
    return {
      key: "gone",
      look: "gone",
      icon: "lock",
      title: "Recording deleted",
      body: `${deleted}The transcript and summary stay.`,
    };
  }

  if (summary && approved) {
    return {
      key: "ready",
      look: "ready",
      icon: "good",
      title: "Ready",
      body: `Approved by ${approver} on ${dayOfYear(session.content_approved_at)}.`,
    };
  }

  if (summary) {
    // A player, reading a summary the GM has not approved yet (D96): it is
    // theirs to read now, and the line says so without pretending it is final.
    const when = session.transcript_updated_at
      ? `Summarized ${lateWhen(session.transcript_updated_at, now)}. `
      : "";
    return {
      key: "unapproved",
      look: "ready",
      icon: "good",
      title: "Ready",
      body: `${when}${gmName} hasn’t approved it yet.`,
    };
  }

  return null;
}

/** While the recording is still being worked on, there is no summary to show. */
export const stillWorking = (session) => session.audio_processing_status === "processing";

/* ── The GM's checklist (D28) ─────────────────────────────────────────────── */

// The checklist lives in `checklist.js`, the one source for both the Review
// tab's rows and the "3 to do" counted from them (the Review tab's `Still to
// do`); said again here for the callers that already read them from this file.
export { stillToDo, toDoCount } from "./checklist.js";

/* ── The page's headings ──────────────────────────────────────────────────── */

/**
 * The headings the Read tab draws, for the Contents: "What happened · Shown at
 * the table · Highlights · Loot & XP · Who was there · Notes", leaving out
 * what the page leaves out.
 *
 * - **Shown at the table**, once there is something that was.
 * - **Highlights** while they load or if they would not (the section is there
 *   to say so), and once loaded only if there are any this reader may read:
 *   a player with nothing approved has no section and no entry (SE-113).
 * - **Loot & XP**, once there is something, or to say it would not load.
 */
export function readSections({ reveals, highlights, ledger }) {
  const has = (read) => read?.status === "done" && (read.result?.length ?? 0) > 0;
  const showHighlights =
    highlights?.status === "busy" ||
    highlights?.status === "failed" ||
    (highlights?.status === "done" && (highlights.result?.length ?? 0) > 0);
  const ledgerRows = ledger?.result
    ? ledger.result.loot.length + ledger.result.xp.length + ledger.result.gold.length
    : 0;
  return [
    { id: "summary", label: WHAT_HAPPENED },
    ...(has(reveals) ? [{ id: "shown", label: SHOWN_AT_THE_TABLE }] : []),
    ...(showHighlights ? [{ id: "highlights", label: HIGHLIGHTS }] : []),
    ...(ledger?.status === "failed" || (ledger?.status === "done" && ledgerRows > 0)
      ? [{ id: "ledger", label: LOOT_AND_XP }]
      : []),
    { id: "who", label: WHO_WAS_THERE },
    { id: "notes", label: NOTES },
  ];
}

/* ── Money ────────────────────────────────────────────────────────────────── */

/**
 * "+1,250 sp", "0 sp", "−12 sp" — the sign is a word as well as a colour (the
 * drawing's `.amt--plus` / `.amt--minus`), and a true minus sign, not a hyphen.
 */
export function signedAmount(amount, currency) {
  const n = Number(amount);
  if (!Number.isFinite(n)) return String(amount ?? "");
  const abs = Math.abs(n).toLocaleString(undefined, { maximumFractionDigits: 2 });
  const sign = n > 0 ? "+" : n < 0 ? "−" : "";
  return `${sign}${abs}${currency ? ` ${currency}` : ""}`;
}
