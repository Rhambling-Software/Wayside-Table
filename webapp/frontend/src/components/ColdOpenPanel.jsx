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
 *
 * `collapsible` is the players' mode (#388). The session page shows the same
 * panel to every member, where a permanent dismissal is the wrong affordance —
 * a player who folds the recap away before the game wants it back during it —
 * so that mode swaps the × for a show/hide toggle on its own storage key. Two
 * keys rather than one because the two gestures mean different things: the
 * shelf's × means "I have read this, stop showing me", and a folded recap on
 * the session page means "not right now".
 */

import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { fetchShelfColdOpen } from "../api/shelf.js";
import InlineError from "./InlineError.jsx";

const dismissKey = (sessionId) => `qb.coldopen.dismissed.${sessionId}`;
const collapsedKey = (sessionId) => `qb.coldopen.collapsed.${sessionId}`;

function readFlag(key) {
  try {
    return window.localStorage.getItem(key) === "1";
  } catch {
    return false; // private mode / storage disabled — just show it
  }
}

function writeFlag(key, on) {
  try {
    if (on) window.localStorage.setItem(key, "1");
    else window.localStorage.removeItem(key);
  } catch {
    /* not worth surfacing — the preference simply won't persist */
  }
}

function recapHeading(recap) {
  const title = recap.title || "the last session";
  if (!recap.confirmed_time) return title;
  const when = new Date(recap.confirmed_time);
  if (Number.isNaN(when.getTime())) return title;
  return `${title} · ${when.toLocaleDateString()}`;
}

/**
 * Both stored preferences are read once, when the panel for a session mounts.
 * Keying the body by session is what keeps "once" true when a page moves from
 * one session to another without unmounting (#182); the alternative was an
 * effect that pushed the stored values back into state afterwards, which is
 * the same remount done by hand and a render later.
 */
export default function ColdOpenPanel({ sessionId, collapsible = false }) {
  return (
    <ColdOpen
      key={`${sessionId}|${collapsible}`}
      sessionId={sessionId}
      collapsible={collapsible}
    />
  );
}

function ColdOpen({ sessionId, collapsible }) {
  const [data, setData] = useState(null);
  // "There is nothing to recap" and "we could not fetch the recap" rendered
  // the same way — as no panel at all (#377). The second is worth one quiet
  // line, because the whole point of the strip is that the GM does not have to
  // remember what happened last time.
  const [loadError, setLoadError] = useState(null);
  // Only one of these is live at a time — see `collapsible` in the header.
  const [dismissed, setDismissed] = useState(
    () => !collapsible && readFlag(dismissKey(sessionId)),
  );
  const [collapsed, setCollapsed] = useState(
    () => collapsible && readFlag(collapsedKey(sessionId)),
  );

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
    writeFlag(dismissKey(sessionId), true);
    setDismissed(true);
  };

  const setFolded = (next) => {
    writeFlag(collapsedKey(sessionId), next);
    setCollapsed(next);
  };

  // Folded away: one line saying there *is* a recap, and the way back to it.
  if (collapsed) {
    return (
      <section
        aria-label="Cold open"
        className="border-b border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900/40 px-6 py-2"
      >
        <button
          type="button"
          onClick={() => setFolded(false)}
          aria-expanded={false}
          className="text-[11px] font-semibold uppercase tracking-wide text-indigo-600 dark:text-indigo-400 transition hover:text-indigo-700 dark:hover:text-indigo-300"
        >
          Previously on — show
        </button>
      </section>
    );
  }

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
                      className="font-medium text-indigo-600 dark:text-indigo-400 transition hover:text-indigo-700 dark:hover:text-indigo-300"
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
                    <span className="ml-1 text-gray-500 dark:text-gray-400">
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

        {collapsible ? (
          <button
            type="button"
            onClick={() => setFolded(true)}
            aria-expanded
            className="shrink-0 text-[11px] text-gray-500 transition hover:text-gray-900 dark:hover:text-white"
          >
            Hide
          </button>
        ) : (
          <button
            type="button"
            onClick={dismiss}
            aria-label="Dismiss cold open"
            className="shrink-0 text-gray-400 transition hover:text-gray-900 dark:hover:text-white"
          >
            ×
          </button>
        )}
      </div>
    </section>
  );
}
