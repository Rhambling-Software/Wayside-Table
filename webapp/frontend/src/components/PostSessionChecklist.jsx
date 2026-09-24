/**
 * PostSessionChecklist — what happened after the recording (#380).
 *
 * One summary event fans out six tasks. Two of them have always reported for
 * themselves — transcription and the wiki suggestions — and four did not: the
 * campaign storyline rebuild, the recap, the next-session title
 * suggestions and the party recap email. For those four there was no status
 * field, no UI, and no log anyone reads, so an LLM that was not configured, a
 * broker that dropped the job and an SMTP host that refused every address all
 * looked exactly like a task that simply had not run yet.
 *
 * The distinction this exists to draw is **failed vs. not run**, so the two
 * never share a colour or a word:
 *
 *   - *No record* — nothing was ever written for this task. Grey and quiet.
 *     Every session summarised before the column existed reads this way, and
 *     that is honest rather than alarming.
 *   - *Skipped* — deliberately not done (journal entries turned off, campaign
 *     archived, storyline hand-edited). Grey, with the reason.
 *   - *Failed* — red, with what went wrong.
 *
 * The reason text is GM-only. It can carry an exception name or a mail-server
 * message, which is noise to a player and belongs with the person who can act
 * on it; the status word itself is shown to everyone, because "the recap email
 * failed" is worth knowing whoever you are.
 */

import { RECAP, STORYLINE, SUGGESTED_WIKI_UPDATES } from "../vocabulary.js";

/** The five states any row can be in, and how each reads. */
const STATE_META = {
  none: { label: "No record", cls: "bg-gray-200 dark:bg-gray-800 text-gray-700 dark:text-gray-400" },
  queued: { label: "Queued", cls: "bg-gray-200 dark:bg-gray-800 text-gray-600 dark:text-gray-400" },
  running: { label: "Running…", cls: "bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-300" },
  succeeded: { label: "Done", cls: "bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-300" },
  skipped: { label: "Skipped", cls: "bg-gray-200 dark:bg-gray-800 text-gray-700 dark:text-gray-400" },
  failed: { label: "Failed", cls: "bg-red-100 text-red-800 dark:bg-red-900/50 dark:text-red-300" },
};

/** audio_processing_status → a checklist state, with its own wording. */
const AUDIO_STATES = {
  processing: { state: "running", label: "Transcribing…" },
  ready: { state: "succeeded", label: "Ready for review" },
  failed: { state: "failed" },
  trashed: { state: "succeeded", label: "Approved" },
  approved: { state: "succeeded", label: "Approved" },
};

/** lore_generation_status → a checklist state. */
const LORE_STATES = {
  pending: { state: "running" },
  extracting: { state: "running" },
  matching: { state: "running" },
  ready: { state: "succeeded", label: "Ready to review" },
  failed: { state: "failed" },
};

/** The recap email is a message to people, so "Done" is the wrong word for it. */
const RECAP_LABELS = { succeeded: "Sent" };

/** Build the six rows in the order they actually happen. */
export function checklistRows(session) {
  const tasks = session?.post_session_tasks ?? {};

  const fromColumn = (value, map, extraError) => {
    const hit = value ? map[value] : null;
    if (!hit) return { state: "none", detail: null };
    return { state: hit.state, label: hit.label, detail: extraError ?? null };
  };

  const fromJson = (key, labels = {}) => {
    const entry = tasks[key];
    if (!entry || !STATE_META[entry.status]) return { state: "none", detail: null };
    return {
      state: entry.status,
      label: labels[entry.status],
      detail: entry.error ?? null,
    };
  };

  return [
    {
      key: "audio",
      name: "Transcript & summary",
      ...fromColumn(
        session?.audio_processing_status,
        AUDIO_STATES,
        session?.audio_processing_error,
      ),
    },
    {
      key: "lore",
      name: SUGGESTED_WIKI_UPDATES,
      ...fromColumn(
        session?.lore_generation_status,
        LORE_STATES,
        session?.lore_generation_error,
      ),
    },
    { key: "campaign_storyline", name: STORYLINE, ...fromJson("campaign_storyline") },
    // D47 retires "journal entry": one session's summary is a Recap.
    { key: "journal_entry", name: RECAP, ...fromJson("journal_entry") },
    { key: "title_suggestions", name: "Next-session titles", ...fromJson("title_suggestions") },
    { key: "recap_email", name: "Recap email", ...fromJson("recap_email", RECAP_LABELS) },
  ];
}

export default function PostSessionChecklist({ session, isGm = false }) {
  const rows = checklistRows(session);

  // Nothing has ever been recorded for this session — a column of six "No
  // record" pills on a session that has not been played yet is noise, not
  // information.
  if (rows.every((r) => r.state === "none")) return null;

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-3">
      <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">
        Post-session processing
      </h3>
      <ul className="space-y-2">
        {rows.map((row) => {
          const meta = STATE_META[row.state] ?? STATE_META.none;
          return (
            <li key={row.key} className="space-y-0.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm truncate">{row.name}</span>
                <span
                  className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium ${meta.cls}`}
                >
                  {row.label ?? meta.label}
                </span>
              </div>
              {isGm && row.detail && (
                <p
                  className={`text-xs ${
                    row.state === "failed" ? "text-red-400" : "text-gray-500 dark:text-gray-500"
                  }`}
                >
                  {row.detail}
                </p>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
