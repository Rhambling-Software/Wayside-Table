/**
 * AddToShelf — pin generated or wiki content onto a session's reference shelf (#241).
 *
 * A shelf belongs to a session, but Prep and the wiki are campaign-scoped,
 * so this control lets the GM choose which session's shelf to add to —
 * defaulting to the campaign's current (in-progress, else next upcoming) session.
 * `card` is the ShelfCardCreate payload, e.g.
 *   { card_kind: "generation", generation_result_id }
 *   { card_kind: "lore", lore_entry_id }
 */

import { useMemo, useState } from "react";
import { Link } from "react-router";
import { addShelfCard } from "../api/shelf.js";
import { soonestFirst } from "../utils/sessionOrder.js";
import { sessionPickerLabel } from "../utils/datetime.js";
import { whyNot } from "../utils/plainError.js";

const UPCOMING_STATUSES = ["proposed", "confirmed", "in_progress"];

// Exported so other surfaces (a wiki article, and the old Prep page
// before it) can pick the same default target session
// without re-deriving the rule.
export function shelfSessions(sessions) {
  // Soonest-first, not the API's newest-created-first (#302) — the option a
  // picker defaults to should be the one at the top of its own list.
  return soonestFirst((sessions || []).filter((s) => UPCOMING_STATUSES.includes(s.status)));
}

export function defaultSessionId(sessions) {
  const list = shelfSessions(sessions);
  const inProgress = list.find((s) => s.status === "in_progress");
  if (inProgress) return inProgress.id;
  // `shelfSessions` is already soonest-first, so this is the earliest dated
  // session, falling back to the first undated one when nothing has a time.
  return list[0]?.id ?? "";
}

export default function AddToShelf({
  sessions,
  card,
  timeZone,
  campaignId = null,
  label = "Add to shelf",
}) {
  const options = useMemo(() => shelfSessions(sessions), [sessions]);
  const [sessionId, setSessionId] = useState(() => defaultSessionId(sessions));
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(null); // { kind, msg } | null

  // A shelf belongs to a session, so with no upcoming session there is nowhere
  // to put this. Rendering nothing said that by saying nothing (#382): the
  // control was simply absent, which reads as "this content cannot be shelved"
  // rather than "schedule a session and it can".
  if (options.length === 0) {
    return (
      <p className="text-xs text-gray-500 dark:text-gray-600">
        No upcoming session to add this to.
        {campaignId ? (
          <>
            {" "}
            <Link
              to={`/campaigns/${campaignId}`}
              className="text-indigo-400 transition hover:text-indigo-300"
            >
              Schedule one first
            </Link>
            .
          </>
        ) : (
          " Schedule one first."
        )}
      </p>
    );
  }

  const add = async () => {
    if (busy || !sessionId) return;
    setBusy(true);
    setStatus(null);
    try {
      await addShelfCard(sessionId, card);
      setStatus({ kind: "ok", msg: "Added to the session’s shelf." });
    } catch (e) {
      setStatus({ kind: "err", msg: whyNot(e, "add it to the shelf") });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-wrap items-center gap-2">
      <select
        value={sessionId}
        onChange={(e) => setSessionId(e.target.value)}
        aria-label="Session shelf"
        className="rounded bg-gray-100 dark:bg-gray-900 px-2 py-1 text-xs text-gray-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-indigo-500"
      >
        {options.map((s) => (
          <option key={s.id} value={s.id}>
            {sessionPickerLabel(s, timeZone)}
          </option>
        ))}
      </select>
      <button
        type="button"
        onClick={add}
        aria-disabled={busy || undefined}
        className="text-xs font-medium text-indigo-400 hover:text-indigo-300 aria-disabled:opacity-50 transition"
      >
        {busy ? "Adding…" : label}
      </button>
      <span role="status" className="text-xs text-emerald-400">
        {status?.kind === "ok" ? status.msg : ""}
      </span>
      {status?.kind === "err" && (
        <span role="alert" className="text-xs text-red-400">
          {status.msg}
        </span>
      )}
    </div>
  );
}
