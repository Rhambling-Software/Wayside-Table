/**
 * Test the bot (D124, #824, lane 10's 7a): the pure words and shapes behind
 * `TestTheBot.jsx`, kept apart so they can be tested without a server.
 *
 * A run moves `recording` → `handing_over` → `transcribing` → `summarising`
 * → `done`, or ends early as `failed` (naming `failed_stage`) or `stopped`
 * (nothing was heard, so nothing after recording ran) — see
 * `app.models.recording_test` for the row this mirrors.
 */

import { listWords } from "../../ui/index.js";

export const STAGE_ORDER = ["recording", "handing_over", "transcribing", "summarising"];

export const STAGE_LABELS = {
  recording: "Recording",
  handing_over: "Handing over",
  transcribing: "Transcribing",
  summarising: "Summarizing",
};

export const FINISHED_STATUSES = new Set(["done", "failed", "stopped"]);

/** One of "done", "now", "wait", "fail", "skip" — a stage row's own state. */
export function stageState(status, key, failedStage) {
  const idx = STAGE_ORDER.indexOf(key);
  if (!FINISHED_STATUSES.has(status)) {
    const cur = STAGE_ORDER.indexOf(status);
    if (cur < 0) return "wait";
    if (idx < cur) return "done";
    if (idx === cur) return "now";
    return "wait";
  }
  if (failedStage) {
    const failIdx = STAGE_ORDER.indexOf(failedStage);
    if (idx < failIdx) return "done";
    if (idx === failIdx) return "fail";
    return "skip";
  }
  if (status === "stopped") {
    // Nothing was heard while it recorded, so nothing after it ran, and
    // nothing went wrong — "stopped", not "failed" (the model's own rule).
    return idx === 0 ? "done" : "skip";
  }
  return "done";
}

/** "Done", "Stopped here", "Now", "Not yet", "Not reached" — read by everyone,
 *  said aloud for a screen reader (the drawing's `stage()`). */
export const STAGE_WORDS = { done: "Done", fail: "Stopped here", now: "Now", wait: "Not yet", skip: "Not reached" };

/** "0:18" from a whole number of seconds. */
export function clock(seconds) {
  const s = Math.max(0, Math.round(Number(seconds) || 0));
  const m = Math.floor(s / 60);
  const rest = String(s % 60).padStart(2, "0");
  return `${m}:${rest}`;
}

/** "2 s", "1 min 14 s" — how long a finished stage took, from its own
 *  `{started_at, finished_at}` (ISO strings); null while either is missing. */
export function stageDuration(stages, key) {
  const entry = (stages || {})[key];
  if (!entry?.started_at || !entry?.finished_at) return null;
  const start = Date.parse(entry.started_at);
  const end = Date.parse(entry.finished_at);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return null;
  const seconds = Math.round((end - start) / 1000);
  if (seconds < 60) return `${seconds} s`;
  const m = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return rest ? `${m} min ${rest} s` : `${m} min`;
}

/**
 * "Hears Dana and Priya · Marcus is in the channel but silent · one not linked
 * to Wayside Table" — what the bot is hearing right now, or has heard, from
 * `heard` (`{speakers: [{name, seconds}], silent: [name], unlinked: n}`).
 *
 * Unlinked people are counted, never named (the model's own rule: nobody with
 * no Wayside Table account has a name Wayside Table may show). `verb` switches
 * between the running tense ("Hears") and the finished one ("Heard").
 */
export function heardSentence(heard, { verb = "Heard" } = {}) {
  if (!heard) return null;
  const speakers = heard.speakers ?? [];
  const silent = heard.silent ?? [];
  const unlinked = heard.unlinked ?? 0;
  if (speakers.length === 0 && silent.length === 0 && unlinked === 0) return null;
  const parts = [];
  parts.push(
    speakers.length ? `${verb} ${listWords(speakers.map((s) => s.name))}` : `${verb} nobody yet`,
  );
  if (silent.length) {
    parts.push(`${listWords(silent)} ${silent.length === 1 ? "is" : "are"} in the channel but silent`);
  }
  if (unlinked > 0) {
    parts.push(`${unlinked === 1 ? "someone" : unlinked} not linked to Wayside Table`);
  }
  return parts.join(" · ");
}

/** The drawing's own title for a failure at each stage — "Nothing heard" for
 *  recording rather than "Stopped at recording", the noun rather than the
 *  gerund for the other two. */
const FAILURE_TITLES = {
  recording: "Nothing heard",
  transcribing: "Stopped at transcription",
  summarising: "Stopped at the summary",
};

/** The same, in the kept list's lower-case sentence ("stopped at …"). */
const FAILURE_PHRASES = {
  recording: "nothing heard",
  transcribing: "stopped at transcription",
  summarising: "stopped at the summary",
};

/** What the result box's own heading says for a failure. */
export const failureTitle = (failedStage) => FAILURE_TITLES[failedStage] || "The test stopped";

/** Who can fix a failure, per D146: the GM for the campaign's own models, the
 *  server's administrators for the server's own transcriber — or, per D223,
 *  "you run this server" when the reader is one of them. Only the transcriber
 *  failure is a server matter: the summariser one is already attributed to
 *  the campaign's own settings below, which stays the GM's to fix whether or
 *  not they also administer the server. */
export function failureSentence(failedStage, error, isAdmin = false) {
  if (!failedStage) return error || null;
  const base = error || "Something went wrong.";
  if (failedStage === "transcribing") {
    return isAdmin
      ? `${base} It's this server's transcriber, and you run this server.`
      : `${base} It's this server's transcriber — its administrators can fix it.`;
  }
  if (failedStage === "summarising") {
    return `${base} The summarizer is this campaign's own, set below in The models that do the work.`;
  }
  return base;
}

/** D223's link into Admin for a failure an administrator can act on, or null
 *  when the failure is the GM's own to fix (the campaign's own summariser) —
 *  never drawn for a reader who isn't an administrator. */
export function failureAdminLink(failedStage) {
  if (failedStage === "transcribing") return { href: "/admin/ai", label: "Admin → AI" };
  return null;
}

/** Mirrors `app.routers.recording_tests.BOT_TOO_OLD` word for word — the only
 *  way the frontend can tell "the bot needs updating" apart from "the bot is
 *  busy" or "nobody's in the voice channel", which are both 409s too and
 *  are not a server matter. */
export const BOT_TOO_OLD_TEXT = "The bot needs updating before it can run a test.";

/** Whether a start refusal is something only this server's administrators can
 *  fix (D223) — the bot not set up, unreachable, or too old — rather than
 *  something about the moment (nobody's in the voice channel, the bot is
 *  already busy). Both "not set up" and "unreachable" answer 503; "too old"
 *  is a 409 with its own fixed sentence. */
export function isServerMatter(status, message) {
  if (status === 503) return true;
  if (status === 409 && message === BOT_TOO_OLD_TEXT) return true;
  return false;
}

/** D223's own words for a start refusal an administrator can act on. */
export const ADMIN_START_SENTENCE = "You run this server.";
export const ADMIN_START_LINK = { href: "/admin/discord", label: "Admin → Discord" };

/** The kept list's chip: "Worked" or "Stopped" (the drawing's `testRuns`). */
export const outcomeWord = (test) => (test.status === "done" ? "Worked" : "Stopped");

/** "3 voices" / "stopped at transcription" / "stopped" — the kept list row's
 *  own detail, read after the person's name ("Dana · 3 voices"). */
export function outcomeDetail(test) {
  if (test.status === "done") {
    const n = test.heard?.speakers?.length;
    return typeof n === "number" ? `${n} ${n === 1 ? "voice" : "voices"}` : "worked";
  }
  if (test.status === "failed") return FAILURE_PHRASES[test.failed_stage] || "stopped";
  return "stopped";
}

/** "chip--on" / "chip--warn" — the kept-list row's chip colour. */
export const outcomeChip = (test) => (test.status === "done" ? "on" : "warn");
