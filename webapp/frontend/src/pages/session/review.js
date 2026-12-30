/**
 * The GM's Review tab, said one way (SESS-4; the drawing's `reviewDoc`; #730,
 * lane 4). Pure, so the page and its tests word each thing the same:
 *
 * - `approvalPlace` / `approvalQuestion` — D95's one approval: where its
 *   button sits, and a question that names every consequence in its real
 *   numbers.
 * - `tallyParts` — D96's "From the table: ✓ 3 say it looks right · ⚠ 1
 *   flagged a problem".
 * - `pendingWords` — D31's saved corrections (D104: "Made this morning").
 * - `rewriteState` — where a rewrite is.
 * - `versionWhat`, `versionName` — D51's versions, by what made each.
 * - `speakerRows`, `talkingFor` — who the recording heard (API-025).
 * - `transcriptLines`, `lineAt` — the transcript, line by line, and the line
 *   an event's citation opens it at (D104).
 * - `reviewSections` — the headings, for the Contents.
 */

import {
  HIGHLIGHTS,
  STARS_AND_WISHES,
  STILL_TO_DO,
  THE_EVENTS,
  THE_RECORDING,
  THE_SUMMARY,
  WHO_WAS_THERE,
} from "../../vocabulary.js";
import { firstName, waitingForVoices, whichDay } from "./read.js";
import { dayOfYear } from "./sessionText.js";

const DAY = 24 * 60 * 60 * 1000;
const plural = (n, one, many) => (n === 1 ? one : many);

/* ── The headings ─────────────────────────────────────────────────────────── */

/**
 * "Still to do · The recording · The summary · The events it was built from ·
 * Who was there · Highlights", with the ids they are drawn under, so the
 * Contents reaches every one.
 */
export const reviewSections = (session, { ai = true } = {}) =>
  ALL_REVIEW_SECTIONS.filter((s) => ai || hasRecording(session) || !["recording", "events"].includes(s.id));

/** Something came of a recording: these stay when AI features are turned off (#1857). */
export const hasRecording = (session) =>
  Boolean(
    session?.audio_processing_status ||
      session?.recorded_seconds ||
      session?.recording_url ||
      (session?.transcript ?? "").trim() ||
      session?.transcript_trashed_at,
  );

const ALL_REVIEW_SECTIONS = [
  { id: "todo", label: STILL_TO_DO },
  { id: "recording", label: THE_RECORDING },
  { id: "summary", label: THE_SUMMARY },
  { id: "events", label: THE_EVENTS },
  { id: "who", label: WHO_WAS_THERE },
  { id: "highlights", label: HIGHLIGHTS },
  { id: "feedback", label: STARS_AND_WISHES },
];

/* ── D95: one approval ────────────────────────────────────────────────────── */

/**
 * Where the one Approve button sits: under **The recording** while the audio
 * is `ready` — waiting on the GM, and about to be binned by approving — and
 * under **The summary** otherwise. Null once it is approved (Withdraw sits
 * under The summary then) and while there is nothing to approve.
 */
export function approvalPlace(session) {
  if (session.content_approved_at) return null;
  if (session.audio_processing_status === "processing") return null;
  // Nothing to approve until the voices are named and the summary written (#1541).
  if (waitingForVoices(session)) return null;
  if (session.audio_processing_status === "ready") return "recording";
  return (session.summary ?? "").trim() ? "summary" : null;
}

/**
 * Approving, asked (D95): the one question, naming every consequence in its
 * real numbers — the bin's grace from the server, the highlights that are
 * still drafts, whether there is a channel to post to at all. Each is its own
 * paragraph, so the list reads as a list.
 */
export function approvalQuestion(session, { drafts = 0 } = {}) {
  const lines = [];
  if (session.audio_processing_status === "ready") {
    const days = session.audio_bin_days;
    lines.push(
      days
        ? `The audio moves to the trash. You can restore it for ${days} ${plural(days, "day", "days")}, then Wayside Table deletes it permanently. The transcript and the summary stay.`
        : "The audio moves to the trash. You can restore it until Wayside Table deletes it permanently. The transcript and the summary stay.",
    );
  }
  // A server from before the field is one that always posted.
  const posts = session.posts_to_discord !== false;
  const hl = drafts
    ? `${drafts} ${plural(drafts, "highlight is", "highlights are")} published to the players`
    : null;
  if (posts && hl) lines.push(`The summary is posted to Discord and its ${hl}.`);
  else if (posts) lines.push("The summary is posted to Discord.");
  else if (hl) lines.push(`Its ${hl}.`);
  if (!session.lore_generation_status && (session.summary || session.transcript)) {
    lines.push("Wayside Table starts looking for suggested wiki updates from it.");
  }
  lines.push("Players are no longer asked whether it looks right.");
  return {
    title: "Approve this session?",
    lines,
    confirm: posts ? "Approve and post" : "Approve session",
  };
}

/* ── D96: the table's tally ───────────────────────────────────────────────── */

/**
 * "✓ 3 say it looks right · ⚠ 1 flagged a problem" — each answer as words,
 * with its icon beside them. Empty when nobody has answered.
 */
export function tallyParts(counts) {
  const { accurate = 0, issues = 0, wrong = 0 } = counts ?? {};
  return [
    accurate > 0 && { icon: "yes", text: `${accurate} ${plural(accurate, "says", "say")} it looks right` },
    issues > 0 && { icon: "warning", text: `${issues} flagged a problem` },
    wrong > 0 && { icon: "no", text: `${wrong} ${plural(wrong, "says", "say")} it’s wrong` },
  ].filter(Boolean);
}

/* ── D31 / D104: saved corrections ────────────────────────────────────────── */

/**
 * When a set was last changed, as a person would say it: "this morning",
 * "yesterday", "on Tuesday", "on September 9" — in the reader's zone.
 */
export function madeWhen(iso, now = Date.now()) {
  const at = new Date(iso);
  const today = new Date(now);
  const midnight = new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime();
  if (at.getTime() >= midnight) {
    const h = at.getHours();
    return h < 12 ? "this morning" : h < 17 ? "this afternoon" : "this evening";
  }
  if (at.getTime() >= midnight - DAY) return "yesterday";
  if (at.getTime() >= midnight - 6 * DAY) {
    return `on ${at.toLocaleDateString(undefined, { weekday: "long" })}`;
  }
  return `on ${dayOfYear(iso)}`;
}

/**
 * The saved corrections' banner (D31): "Three changes waiting to be applied".
 *
 * - `fresh` — changed during this visit: "Saved as you made them — they will
 *   still be here if you close this."
 * - otherwise, found on arrival: "Made this morning." (D104: the server knows
 *   when, not on which device), and by whom when it was another GM.
 * - `stale` — made against a summary that has been written again since:
 *   they can only be discarded.
 */
export function pendingWords({ count, updatedAt, by, fresh, stale, now = Date.now() }) {
  const one = count === 1;
  const discard = one ? "Discard it" : `Discard the ${count}`;
  if (stale) {
    return {
      title: `${count} ${plural(count, "change was", "changes were")} made to an older summary`,
      body: `The summary was rewritten since then, so ${one ? "it" : "they"} can no longer be applied.`,
      discard,
    };
  }
  const rest = "Nothing changes in the summary until you rewrite it.";
  const made = fresh
    ? `Saved as you made ${one ? "it" : "them"}. ${one ? "It’ll" : "They’ll"} still be here if you close this.`
    : `Made${by ? ` by ${by}` : ""}${updatedAt ? ` ${madeWhen(updatedAt, now)}` : ""}.`;
  return {
    title: `${count} ${plural(count, "change", "changes")} waiting to be applied`,
    body: `${made} ${rest}`,
    discard,
  };
}

/* ── A rewrite ────────────────────────────────────────────────────────────── */

/** Whole minutes since `iso`. */
export const minutesSince = (iso, now = Date.now()) =>
  Math.max(0, Math.floor((now - Date.parse(iso)) / 60_000));

/**
 * Where a rewrite is, from `GET …/summary-recompose`: `running`, `stale` (the
 * server's call — it has shown nothing for too long, and can be started
 * again), `failed` (with the model's error), `done`, or null when none was
 * ever asked for.
 */
export function rewriteState(recompose) {
  const status = recompose?.status;
  if (status === "pending") return recompose.stale ? "stale" : "running";
  if (status === "failed" || status === "done") return status;
  return null;
}

/* ── D51: versions ────────────────────────────────────────────────────────── */

const whose = (v, me) =>
  v.created_by ? (v.created_by.id === me ? "you" : (firstName({ display_name: v.created_by.name }) ?? "someone")) : null;

/** What made a version, for its row: "Rewritten after two corrections", "Your edit". */
export function versionWhat(v, me) {
  const who = whose(v, me);
  switch (v.source) {
    case "pipeline":
      return "From the recording";
    case "rewrite": {
      const n = v.correction_count ?? 0;
      return n > 0
        ? `Rewritten after ${n} ${plural(n, "correction", "corrections")}`
        : "Rewritten from the events";
    }
    case "gm_edit":
      return who === "you" ? "Your edit" : who ? `${who}’s edit` : "An edit";
    case "put_back":
      return who ? `Restored by ${who}` : "Restored";
    case "import":
      return "Imported";
    case "erasure":
      return "A member’s lines removed";
    default:
      return "From before versions were kept";
  }
}

/**
 * A version named in a sentence: "Restore **your edit** from Sunday?".
 * `what` is the text it is a version of: "summary" or "transcript" (#1491).
 */
export function versionName(v, me, what = "summary") {
  const who = whose(v, me);
  switch (v.source) {
    case "pipeline":
      return "the version from the recording";
    case "rewrite":
      return "the rewrite";
    case "gm_edit":
      return who === "you" ? "your edit" : who ? `${who}’s edit` : "that edit";
    case "import":
      return `the imported ${what}`;
    case "put_back":
      return "that version";
    case "erasure":
      return "the version with a member’s lines removed";
    default:
      return `the older ${what}`;
  }
}

/** "Restore your edit from Sunday?" */
export const putBackTitle = (v, me, now = Date.now(), what = "summary") =>
  `Restore ${versionName(v, me, what)} from ${whichDay(v.created_at, now)}?`;

/**
 * Process again's question (#1491): what it replaces, what it keeps, and
 * about how long it takes. `minutes` is the server's estimate, or null.
 */
export function processAgainTakes(minutes) {
  return minutes
    ? `It takes about ${minutes} minutes.`
    : "It can take a while: about half as long as the recording.";
}

/* ── API-025: who the recording heard ─────────────────────────────────────── */

/** "1 h 21 m", "38 m", "1 m 30 s", "45 s" — how long a voice talked. */
export function talkingFor(seconds) {
  const s = Math.round(Number(seconds) || 0);
  if (s < 60) return `${s} s`;
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (h) return m ? `${h} h ${m} m` : `${h} h`;
  const rest = s % 60;
  return m < 5 && rest ? `${m} m ${rest} s` : `${m} m`;
}

const median = (xs) => {
  const sorted = [...xs].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
};

/** The member a transcript's speaker label names — by name, first name or character. */
export function memberFor(label, members = []) {
  const want = String(label ?? "").trim().toLowerCase();
  if (!want) return null;
  return (
    members.find((m) => (m.display_name ?? "").toLowerCase() === want) ??
    members.find((m) => (firstName(m) ?? "").toLowerCase() === want) ??
    members.find((m) => (m.character_name ?? "").toLowerCase() === want) ??
    null
  );
}

/**
 * The speakers table's rows. A voice **looks thin** when its lines are far
 * fewer than its talking suggests: several minutes of speech that came out as
 * a handful of very long lines, which is what a track that did not transcribe
 * well looks like from the transcript's side (the stats are the transcript's,
 * not the audio's — `transcript_qa_service`).
 */
export function speakerRows(stats, members = []) {
  const rows = (stats ?? []).map((s) => {
    const member = memberFor(s.speaker_label, members);
    return {
      key: `${s.track_owner_id}-${s.speaker_label}`,
      who: s.speaker_label,
      pronouns: member?.pronouns ?? null,
      seconds: Number(s.spoken_seconds) || 0,
      lines: Number(s.segment_count) || 0,
    };
  });
  const perLine = rows.filter((r) => r.lines > 0).map((r) => r.seconds / r.lines);
  const typical = perLine.length > 1 ? median(perLine) : null;
  return rows.map((r) => ({
    ...r,
    talking: talkingFor(r.seconds),
    thin:
      typical != null && r.lines > 0 && r.seconds >= 300 && r.seconds / r.lines > 4 * typical,
  }));
}

/** "6 voices · one looks thin" */
export function speakersSub(rows) {
  const n = rows.length;
  const thin = rows.filter((r) => r.thin).length;
  const voices = `${n} ${plural(n, "voice", "voices")}`;
  return thin ? `${voices} · ${thin} ${plural(thin, "looks", "look")} thin` : voices;
}

/* ── The transcript ───────────────────────────────────────────────────────── */

const LINE = /^\[(\d{1,2}:\d{2}:\d{2})(?:-\d{1,2}:\d{2}:\d{2})?\]\s+([^:]{1,80}?):\s?(.*)$/;

/**
 * The transcript, line by line: `{ t, who, said }` from `[00:38:12] Priya:
 * …` (a line that overlapped another carries a range, and reads by its
 * start). A line in no such shape — a GM's hand edit — keeps its words, with
 * no time and nobody named.
 */
export function transcriptLines(text) {
  return String(text ?? "")
    .split("\n")
    .filter((line) => line.trim())
    .map((line) => {
      const m = LINE.exec(line.trim());
      return m ? { t: m[1], who: m[2].trim(), said: m[3] } : { t: null, who: null, said: line };
    });
}

export const stampSeconds = (stamp) => {
  const m = /^(\d{1,2}):(\d{2}):(\d{2})$/.exec(String(stamp ?? "").trim());
  return m ? Number(m[1]) * 3600 + Number(m[2]) * 60 + Number(m[3]) : null;
};

/**
 * The transcript line an event's citation points at (D104): the line at that
 * time, or the first one after it when a hand edit moved it. -1 when there is
 * none, or the time is not one.
 */
export function lineAt(lines, stamp) {
  const want = stampSeconds(stamp);
  if (want == null) return -1;
  let after = -1;
  for (let i = 0; i < lines.length; i++) {
    const s = stampSeconds(lines[i].t);
    if (s == null) continue;
    if (s === want) return i;
    if (s > want && after < 0) after = i;
  }
  return after;
}
