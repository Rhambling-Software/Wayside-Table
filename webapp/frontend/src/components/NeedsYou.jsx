/**
 * NeedsYou — the dashboard's answer to "is there anything I should do?" (#368).
 *
 * The dashboard used to be a campaign list and nothing else. Everything
 * actually waiting on you was one or two clicks inside a campaign: a vote you
 * had not cast, a session you had not RSVPed to, a transcript sitting in
 * "ready" for you to approve, suggested wiki updates nobody had reviewed, a
 * recording running right now. The only hint any of it existed was a
 * non-clickable "Next session in 3d 4h".
 *
 * Two rules this section lives or dies by:
 *
 *  - **Absent when empty.** Not an empty box, not "You're all caught up!" — a
 *    section that is present every day is a section people stop reading, and
 *    nothing pending is the ordinary state.
 *  - **Every row goes somewhere.** A list of things you cannot act on from
 *    where you are standing is a worse version of not being told.
 *
 * The kind labels come from `vocabulary.js`, so a suggested wiki update is
 * called the same thing here as it is on the page it links to (#379).
 */

import { useEffect, useState } from "react";
import { Link } from "react-router";
import { fetchAttention } from "../api/users.js";
import { SUGGESTED_WIKI_UPDATES } from "../vocabulary.js";

/** What each kind is called, and how loudly it says it. */
const KIND_META = {
  in_progress: { label: "Session in progress", cls: "bg-red-900/50 text-red-300" },
  vote: { label: "Vote on a time", cls: "bg-indigo-900/50 text-indigo-300" },
  rsvp: { label: "RSVP", cls: "bg-amber-900/50 text-amber-300" },
  approve_transcript: {
    label: "Transcript to review",
    cls: "bg-blue-900/50 text-blue-300",
  },
  wiki_suggestions: {
    label: SUGGESTED_WIKI_UPDATES,
    cls: "bg-emerald-900/50 text-emerald-300",
  },
};

/** The right-hand detail for a row: a count, a date, or nothing. */
export function itemDetail(item) {
  if (item.kind === "wiki_suggestions") {
    const n = item.count ?? 0;
    return `${n} waiting`;
  }
  if (!item.when) return null;
  return new Date(item.when).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function NeedsYou() {
  const [items, setItems] = useState([]);

  useEffect(() => {
    const controller = new AbortController();
    fetchAttention({ signal: controller.signal })
      .then((data) => setItems(data?.items ?? []))
      .catch(() => {
        // A supplementary section: if it cannot load, it is simply not there.
        // Failing here must never take the campaign list down with it.
        setItems([]);
      });
    return () => controller.abort();
  }, []);

  if (items.length === 0) return null;

  return (
    // The id is the Contents' "Needs you" entry landing somewhere (lane 1):
    // the rail counts what is here, so the count has to have a door.
    <section
      id="needs-you"
      className="mb-6 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5"
    >
      <h2 className="text-sm font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-400 mb-3">
        Needs you
      </h2>
      <ul className="space-y-2">
        {items.map((item) => {
          const meta = KIND_META[item.kind];
          if (!meta) return null; // a kind this build does not know about
          const detail = itemDetail(item);
          return (
            <li key={`${item.kind}-${item.session_id ?? item.campaign_id}`}>
              <Link
                to={item.href}
                className="flex items-center justify-between gap-3 rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 px-4 py-2.5 hover:border-gray-300 dark:hover:border-gray-700 transition"
              >
                <span className="flex items-center gap-2 min-w-0">
                  <span
                    className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium ${meta.cls}`}
                  >
                    {meta.label}
                  </span>
                  <span className="truncate text-sm">{item.title}</span>
                </span>
                <span className="shrink-0 text-xs text-gray-500 dark:text-gray-500 text-right">
                  <span className="block">{item.campaign_name}</span>
                  {detail && <span className="block">{detail}</span>}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
