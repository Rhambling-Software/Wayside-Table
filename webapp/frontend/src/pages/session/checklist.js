/**
 * What is still to do after a session: the GM's checklist (D28; SESS-4's
 * `## Still to do`; the drawing's `checklist`; #730, lane 4).
 *
 * **One source.** The Review tab draws these rows, and the Read tab's
 * "Review · 3 to do" counts the ones that are not finished — both from
 * `checklistRows`, so the count can never disagree with the list it counts.
 *
 * Five rows, in the order they happen (D47 and D98 took the journal's away):
 *
 * 1. **Transcript & summary** — approved, and when; or where the recording
 *    is on its way there.
 * 2. **Suggested wiki updates** — reading, matching, ready (with how many),
 *    failed, stuck, or not looked for yet; each with what can be done.
 * 3. **Campaign storyline**, 4. **Next-session titles**, 5. **Recap email** —
 *    the post-session tasks (#380), the email "Sent" and to how many. Since
 *    D162 the recap only fires on approval, so before that the row has no
 *    record to read at all; it reads `session.recap_email_forecast` instead
 *    (#871) — "To four people, once you approve" or "Skipped", the same
 *    truth the send would find, computed without sending anything.
 *
 * Each row is `{ id, label, pill, note, action, todo }`. `pill` is a key of
 * `CHECK_WORDS` — always a word, never a colour alone. `note` is the line
 * under it, which is also where a failure or a skip says why. `action`, when
 * there is one, is `{ kind, label }`. `todo` is whether it counts as still to
 * do: queued, running, failed, or a summary waiting for its GM. A row with no
 * record is not counted — nothing was asked of it.
 */

import { SUGGESTED_WIKI_UPDATES } from "../../vocabulary.js";
import { waitingForVoices } from "./read.js";
import { dayOfYear } from "./sessionText.js";

/**
 * How long a wiki run may show no progress before it is taken as stuck —
 * `LORE_GENERATION_STALE_AFTER` in `routers/sessions.py`. The server is the
 * authority (it refuses a second run it still thinks is live), so a drift
 * costs a refused click with its reason, never a duplicate run.
 */
export const LORE_STALE_AFTER_MS = 30 * 60 * 1000;
const LORE_RUNNING = new Set(["pending", "extracting", "matching"]);

/** A sentence that ends as one, whatever the server's text ended with. */
const sentence = (text) => {
  const t = String(text ?? "").trim();
  if (!t) return "";
  return /[.!?…]$/.test(t) ? t : `${t}.`;
};

const on = (iso) => (iso ? dayOfYear(iso) : null);

/** Whole minutes a wiki run has shown nothing, once it is past the limit; else null. */
export function loreStuckFor(session, now = Date.now()) {
  if (!LORE_RUNNING.has(session.lore_generation_status)) return null;
  const at = Date.parse(session.lore_generation_progress_at ?? "");
  if (!Number.isFinite(at)) return null;
  const quiet = now - at;
  return quiet > LORE_STALE_AFTER_MS ? Math.floor(quiet / 60_000) : null;
}

/* ── 1. The transcript and the summary ────────────────────────────────────── */

function summaryRow(session) {
  const row = { id: "summary", label: "Transcript & summary", action: null };
  const status = session.audio_processing_status;
  const summary = Boolean((session.summary ?? "").trim());
  if (session.content_approved_at) {
    return { ...row, pill: "done", note: `Approved ${on(session.content_approved_at)}`, todo: false };
  }
  if (status === "processing") {
    return session.processing_wait
      ? {
          ...row,
          pill: "queued",
          note: session.processing_wait.unanswered ? "Waiting for the transcription server" : "Waiting its turn",
          todo: true,
        }
      : {
          ...row,
          pill: "running",
          note: session.voices_named_at ? "Writing the summary" : "Transcribing and summarizing",
          todo: true,
        };
  }
  if (status === "failed") {
    return {
      ...row,
      pill: "failed",
      note: sentence(session.audio_processing_error) || "Wayside Table couldn’t transcribe it.",
      todo: true,
    };
  }
  if (waitingForVoices(session)) {
    return { ...row, pill: "waiting", note: "Waiting for you to name the voices", todo: true };
  }
  if (summary || status === "ready") {
    return { ...row, pill: "waiting", note: "Ready for you to look over", todo: true };
  }
  if (status === "trashed" && session.audio_processing_error) {
    // Nothing the GM can do from here: the recording is in the bin, and only
    // an admin can bring it back to try again.
    return {
      ...row,
      pill: "failed",
      note: "Wayside Table couldn’t transcribe it. The recording is in the trash.",
      todo: false,
    };
  }
  return { ...row, pill: "none", note: "Nothing was recorded", todo: false };
}

/* ── 2. Suggested wiki updates (SE-053, SE-063) ───────────────────────────── */

function wikiRow(session, now) {
  const row = { id: "lore", label: SUGGESTED_WIKI_UPDATES, action: null };
  const status = session.lore_generation_status;
  const canLook = Boolean(session.summary || session.transcript);
  const stuck = loreStuckFor(session, now);
  if (stuck != null) {
    return {
      ...row,
      pill: "running",
      note: `No progress for ${stuck} minutes`,
      action: { kind: "again", label: "Look for wiki updates again" },
      todo: true,
    };
  }
  switch (status) {
    case "pending":
      return { ...row, pill: "queued", note: "Waiting its turn", todo: true };
    case "extracting":
      return { ...row, pill: "running", note: "Reading the transcript…", todo: true };
    case "matching":
      return { ...row, pill: "running", note: "Matching against the wiki…", todo: true };
    case "ready": {
      const n = session.wiki_suggestion_count;
      if (n === 0) return { ...row, pill: "done", note: "None left to review", todo: false };
      return {
        ...row,
        pill: "done",
        note:
          n == null
            ? "Suggested wiki updates ready"
            : `${n} suggested wiki ${n === 1 ? "update" : "updates"} ready`,
        action: { kind: "review", label: "Review the updates" },
        todo: false,
      };
    }
    case "failed":
      return {
        ...row,
        pill: "failed",
        note: sentence(session.lore_generation_error) || "The model didn’t answer.",
        action: canLook ? { kind: "again", label: "Look for wiki updates again" } : null,
        todo: true,
      };
    default:
      return {
        ...row,
        pill: "none",
        note: "Not looked for yet",
        action: canLook ? { kind: "again", label: "Suggest wiki updates" } : null,
        todo: false,
      };
  }
}

/* ── 3–5. The post-session tasks (#380) ───────────────────────────────────── */

const TASKS = [
  {
    key: "campaign_storyline",
    label: "Campaign storyline",
    running: "Writing it…",
    done: (e) => `Updated ${on(e.at)}`,
  },
  {
    key: "title_suggestions",
    label: "Next-session titles",
    running: "Suggesting titles…",
    done: (e) => `Suggested ${on(e.at)}`,
  },
  {
    key: "recap_email",
    label: "Recap email",
    running: "Sending…",
    pill: "sent",
    // "To four people, September 9", when the task counted them; a partial
    // send says so in its own words ("Sent to 3 of 4 recipients.").
    done: (e) => {
      if (e.error) return sentence(e.error);
      const who =
        e.sent != null ? `To ${e.sent} ${e.sent === 1 ? "person" : "people"}` : "Sent";
      return e.at ? `${who}, ${on(e.at)}` : who;
    },
  },
];

function taskRow(session, task) {
  const row = { id: task.key, label: task.label, action: null };
  const entry = session.post_session_tasks?.[task.key];
  switch (entry?.status) {
    case "queued":
      return { ...row, pill: "queued", note: "Waiting its turn", todo: true };
    case "running":
      return { ...row, pill: "running", note: task.running, todo: true };
    case "succeeded":
      return {
        ...row,
        pill: task.pill ?? "done",
        note: entry.at || entry.error || entry.sent != null ? task.done(entry) : null,
        todo: false,
      };
    case "skipped":
      return { ...row, pill: "skipped", note: sentence(entry.error) || null, todo: false };
    case "failed":
      return { ...row, pill: "failed", note: sentence(entry.error) || "It didn’t finish.", todo: true };
    default:
      // The recap email alone has something truthful to say before it has a
      // record at all (D162, #871): it no longer fires until the GM
      // approves, so "no record" here would read as if nothing were ever
      // going to happen, when really it is only waiting on the one action
      // the "Transcript & summary" row above is already asking for.
      if (task.key === "recap_email" && session.recap_email_forecast) {
        const { skip_reason: skipReason, recipient_count: n } = session.recap_email_forecast;
        if (skipReason) return { ...row, pill: "skipped", note: sentence(skipReason), todo: false };
        const who = n != null ? `To ${n} ${n === 1 ? "person" : "people"}` : "Sent";
        return { ...row, pill: "waiting", note: `${who}, once you approve`, todo: false };
      }
      return { ...row, pill: "none", note: null, todo: false };
  }
}

/* ── The list, and what is left on it ─────────────────────────────────────── */

/** With AI features off (#1857), only what is there already is left to do. */
function withoutAi(row) {
  if (row.id === "summary") return row.pill === "done" || row.pill === "waiting" ? row : null;
  if (row.id === "lore") return row.action?.kind === "review" ? row : null;
  return row.id === "title_suggestions" ? null : row;
}

/** The five rows, in the order they happen. `ai` is the campaign's switch. */
export function checklistRows(session, { now = Date.now(), ai = true } = {}) {
  const rows = [summaryRow(session), wikiRow(session, now), ...TASKS.map((t) => taskRow(session, t))];
  return ai ? rows : rows.filter(withoutAi);
}

/**
 * The rows not finished yet — queued, running, failed, or waiting for the GM
 * — which the Review tab counts ("3 to do").
 */
export function stillToDo(session, { ai = true } = {}) {
  return checklistRows(session, { ai })
    .filter((r) => r.todo)
    .map(({ id, label }) => ({ id, label }));
}

/** "3 to do", or nothing when nothing is. */
export function toDoCount(session, { ai = true } = {}) {
  const n = stillToDo(session, { ai }).length;
  return n ? `${n} to do` : null;
}
