/**
 * ColdOpenPanel — the shelf's warm cold-open (#248).
 *
 * Session N+1 shouldn't start from a blank board. This is the "previously on"
 * strip at the top of the shelf: the last session's recap, the quests still open,
 * and a note of how many cards rode in from earlier.
 *
 * A failed read is not "nothing to recap" and does not render as one: it gets
 * a single line and a retry, in the same strip (#377).
 *
 * Dismissal is remembered per session in localStorage — once play starts the GM
 * wants the board, not the preamble, and reloading mid-session shouldn't bring
 * the panel back. A new session gets its own key, so next time it shows again.
 */

import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { fetchShelfColdOpen } from "../api/shelf.js";
import InlineError from "./InlineError.jsx";

const dismissKey = (sessionId) => `qb.coldopen.dismissed.${sessionId}`;

function readDismissed(sessionId) {
  try {
    return window.localStorage.getItem(dismissKey(sessionId)) === "1";
  } catch {
    return false; // private mode / storage disabled — just show it
  }
}

function writeDismissed(sessionId) {
  try {
    window.localStorage.setItem(dismissKey(sessionId), "1");
  } catch {
    /* not worth surfacing — dismissal simply won't persist */
  }
}

function recapHeading(recap) {
  const title = recap.title || "the last session";
  if (!recap.confirmed_time) return title;
  const when = new Date(recap.confirmed_time);
  if (Number.isNaN(when.getTime())) return title;
  return `${title} · ${when.toLocaleDateString()}`;
}

export default function ColdOpenPanel({ sessionId }) {
  const [data, setData] = useState(null);
  // "There is nothing to recap" and "we could not fetch the recap" rendered
  // the same way — as no panel at all (#377). The second is worth one quiet
  // line, because the whole point of the strip is that the GM does not have to
  // remember what happened last time.
  const [loadError, setLoadError] = useState(null);
  const [dismissed, setDismissed] = useState(() => readDismissed(sessionId));

  useEffect(() => {
    setDismissed(readDismissed(sessionId));
  }, [sessionId]);

  const load = useCallback(() => {
    setLoadError(null);
    return fetchShelfColdOpen(sessionId)
      .then(setData)
      .catch((e) => setLoadError(e.message));
  }, [sessionId]);

  useEffect(() => {
    let aborted = false;
    fetchShelfColdOpen(sessionId)
      .then((d) => {
        if (!aborted) {
          setData(d);
          setLoadError(null);
        }
      })
      .catch((e) => {
        if (!aborted) setLoadError(e.message);
      });
    return () => {
      aborted = true;
    };
  }, [sessionId]);

  if (dismissed) return null;

  // Quiet, but not silent: one line where the recap would have been, and a way
  // to ask again. No dismiss control — there is nothing here to get out of the
  // way of, and it goes as soon as a read succeeds.
  if (loadError) {
    return (
      <section
        aria-label="Cold open"
        className="border-b border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900/40 px-6 py-2"
      >
        <InlineError message="Couldn't load the recap of last session." onRetry={load} />
      </section>
    );
  }

  if (!data) return null;

  // `open_loops` is the API's name for them; to a GM they are open quests (#379).
  const { previously_on: recap, open_loops: openQuests = [], carried_count: carried } = data;
  // Nothing to say — a first session with no threads yet. Stay out of the way.
  if (!recap && openQuests.length === 0 && !carried) return null;

  const dismiss = () => {
    writeDismissed(sessionId);
    setDismissed(true);
  };

  return (
    <section
      aria-label="Cold open"
      className="border-b border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900/40 px-6 py-3"
    >
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0 flex-1 space-y-3">
          {recap && (
            <div>
              <h2 className="text-[11px] font-semibold uppercase tracking-wide text-indigo-500">
                Previously on
              </h2>
              <p className="mt-0.5 text-xs font-medium text-gray-700 dark:text-gray-300">
                {recapHeading(recap)}
              </p>
              <p className="mt-1 whitespace-pre-wrap break-words text-xs text-gray-600 dark:text-gray-400">
                {recap.summary}
                {recap.truncated && (
                  <>
                    {"… "}
                    <Link
                      to={`/sessions/${recap.session_id}`}
                      className="font-medium text-indigo-400 transition hover:text-indigo-300"
                    >
                      read the full recap
                    </Link>
                  </>
                )}
              </p>
            </div>
          )}

          {openQuests.length > 0 && (
            <div>
              <h2 className="text-[11px] font-semibold uppercase tracking-wide text-amber-500">
                Open quests ({openQuests.length})
              </h2>
              <ul className="mt-1 flex flex-wrap gap-x-3 gap-y-1">
                {openQuests.map((quest) => (
                  <li
                    key={quest.id}
                    className="text-xs text-gray-600 dark:text-gray-400"
                  >
                    {quest.title}
                    <span className="ml-1 text-gray-400 dark:text-gray-600">
                      ({quest.status})
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {carried > 0 && (
            <p className="text-[11px] text-gray-500 dark:text-gray-500">
              {carried} card{carried === 1 ? "" : "s"} carried forward onto this shelf.
            </p>
          )}
        </div>

        <button
          type="button"
          onClick={dismiss}
          aria-label="Dismiss cold open"
          className="shrink-0 text-gray-400 transition hover:text-gray-900 dark:hover:text-white"
        >
          ×
        </button>
      </div>
    </section>
  );
}
