/**
 * WikiSearch — find a wiki article by name (#396).
 *
 * The wiki had no search at all: the only way to reach an article was to know
 * which of thirteen categories it was filed under and scroll the rail. That is
 * fine for a campaign with twenty articles and useless for one with three
 * hundred — which is what a campaign that has been recorded for a year has.
 *
 * The search is done by the backend (`GET /campaigns/:id/lore?search=`), not by
 * filtering what the sidebar happens to have loaded. That matters twice over:
 * the sidebar holds one page of entries, so a client-side filter could only
 * ever find what was already on screen; and the backend's search spans the
 * body, the aliases and the visible structured fields as well as the title, so
 * "the innkeeper with the limp" finds Bram even when nobody remembers his name.
 *
 * Results are titles only, deliberately: an entry-type chip here would be a
 * fourth copy of the type-label map that already exists in three pages, and
 * that is a cleanup, not this issue.
 */

import { useEffect, useState } from "react";
import { Link } from "react-router";
import { fetchLoreEntriesPage } from "../api/campaigns.js";

// Short enough not to feel laggy, long enough that a burst of typing is one
// request. The backend's search loads the campaign's entries and filters them
// in Python, so a request per keystroke is not free.
const DEBOUNCE_MS = 200;
// Below two characters a search matches most of the wiki and helps nobody.
const MIN_QUERY = 2;
const RESULT_LIMIT = 20;

export default function WikiSearch({ campaignId, className = "" }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState(null); // null until a search has run
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState(null);

  const term = query.trim();
  const active = term.length >= MIN_QUERY;

  useEffect(() => {
    if (!active) {
      setResults(null);
      setError(null);
      setSearching(false);
      return undefined;
    }
    let cancelled = false;
    setSearching(true);
    const timer = setTimeout(() => {
      fetchLoreEntriesPage(campaignId, { search: term, limit: RESULT_LIMIT })
        .then(({ items }) => {
          if (cancelled) return;
          setResults(items ?? []);
          setError(null);
        })
        .catch((e) => {
          if (cancelled) return;
          setResults([]);
          setError(`Couldn't search the wiki: ${e.message}`);
        })
        .finally(() => {
          if (!cancelled) setSearching(false);
        });
    }, DEBOUNCE_MS);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [campaignId, term, active]);

  return (
    <div className={className}>
      <input
        type="search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        aria-label="Search the wiki"
        placeholder="Search the wiki…"
        className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-3 py-1.5 text-sm placeholder:text-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
      />
      {active && (
        <div className="mt-2">
          {error ? (
            <p className="text-xs text-red-400">{error}</p>
          ) : results === null ? (
            <p className="text-xs text-gray-500">Searching…</p>
          ) : results.length === 0 ? (
            <p className="text-xs text-gray-500">
              {searching ? "Searching…" : `No articles match “${term}”.`}
            </p>
          ) : (
            <ul className="space-y-0.5 rounded-lg border border-gray-200 dark:border-gray-800 p-1">
              {results.map((entry) => (
                <li key={entry.id}>
                  <Link
                    to={`/campaigns/${campaignId}/wiki/${entry.id}`}
                    className="block truncate rounded px-2 py-1 text-xs text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-white transition"
                  >
                    {entry.title}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
