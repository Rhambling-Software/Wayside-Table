/**
 * LorePicker — searchable, grouped, chip-based selector for grounding a GM
 * Prep tool in existing wiki articles (#234).
 *
 * Replaces the flat, unsorted checkbox lists the bespoke panels used, which did
 * not scale past small campaigns. Selected entries render as removable chips; a
 * search box queries the server (`fetchLoreEntries`, server-side search + type
 * filter) and shows results grouped by entry type. An optional
 * `suggestedEntries` row pre-offers the most relevant lore (e.g. session-linked
 * / open-thread / recently-updated) for one-tap grounding.
 *
 * Controlled. The parent owns the selection and maps it to ids for the request:
 *   multiple=true  → `value` is an array of entry objects; onChange(nextArray)
 *   multiple=false → `value` is a single entry object or null; onChange(entryOrNull)
 * Keeping full entry objects (not just ids) means chips always have a title
 * without a second fetch.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { fetchLoreEntries } from "../api/campaigns.js";

const ENTRY_TYPE_LABELS = {
  player_character: "Player Characters",
  npc: "NPCs",
  settlement: "Settlements",
  country: "Countries",
  geography: "Geography",
  organization: "Organizations",
  deity: "Deities",
  business: "Businesses",
  historical_event: "Historical Events",
  artifact: "Artifacts",
  creature: "Creatures",
  concept: "Concepts",
  document: "Documents",
};

function typeLabel(t) {
  return ENTRY_TYPE_LABELS[t] || (t ? t.replace(/_/g, " ") : "Other");
}

export default function LorePicker({
  campaignId,
  value,
  onChange,
  multiple = true,
  entryType = null, // restrict results to one LoreType (e.g. "npc")
  suggestedEntries = [], // optional pre-relevant entries for one-tap add
  label = "Ground in existing wiki articles (optional)",
  placeholder = "Search the wiki…",
}) {
  const selected = multiple ? (value ?? []) : value ? [value] : [];
  // `selected` is re-derived from value+multiple every render; key the memo on
  // those so it stays stable instead of recomputing each render.
  const selectedIds = useMemo(
    () => new Set(selected.map((e) => e.id)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [value, multiple],
  );

  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [open, setOpen] = useState(false);
  const boxRef = useRef(null);

  // What the results in hand were fetched for. "Loading" is then the plain
  // question "are these the results for what is typed now?", answered during
  // render, rather than a flag the effect has to remember to raise.
  const searchKey = `${campaignId}|${query}|${entryType ?? ""}`;
  const [resultsFor, setResultsFor] = useState(null);
  const loading = open && resultsFor !== searchKey;

  // Debounced server search. An empty query still fetches a first page so the
  // dropdown can be browsed; the server caps the list size.
  useEffect(() => {
    if (!open) return undefined;
    let aborted = false;
    const timer = setTimeout(() => {
      fetchLoreEntries(campaignId, {
        search: query || undefined,
        entryType: entryType || undefined,
      })
        .then((data) => {
          if (!aborted) setResults(Array.isArray(data) ? data : []);
        })
        .catch(() => {
          if (!aborted) setResults([]);
        })
        .finally(() => {
          if (!aborted) setResultsFor(searchKey);
        });
    }, 200);
    return () => {
      aborted = true;
      clearTimeout(timer);
    };
  }, [campaignId, query, entryType, open, searchKey]);

  // Close the dropdown on an outside click.
  useEffect(() => {
    if (!open) return undefined;
    const onDoc = (e) => {
      if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open]);

  const add = (entry) => {
    if (multiple) {
      if (!selectedIds.has(entry.id)) onChange([...selected, entry]);
    } else {
      onChange(entry);
      setOpen(false);
    }
    setQuery("");
  };

  const remove = (id) => {
    if (multiple) onChange(selected.filter((e) => e.id !== id));
    else onChange(null);
  };

  // Group unselected results by entry type, preserving the server's order.
  const groups = useMemo(() => {
    const order = [];
    const byType = new Map();
    for (const e of results) {
      if (selectedIds.has(e.id)) continue;
      const key = e.entry_type || "other";
      if (!byType.has(key)) {
        byType.set(key, []);
        order.push(key);
      }
      byType.get(key).push(e);
    }
    return order.map((k) => [k, byType.get(k)]);
  }, [results, selectedIds]);

  const suggestable = suggestedEntries.filter((e) => !selectedIds.has(e.id));

  return (
    <div ref={boxRef} className="space-y-1.5">
      <span className="block text-xs text-gray-500 dark:text-gray-500">{label}</span>

      {selected.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {selected.map((e) => (
            <span
              key={e.id}
              className="inline-flex items-center gap-1 rounded-full border border-indigo-500/40 bg-indigo-600/20 px-2 py-0.5 text-xs text-indigo-200"
            >
              {e.title}
              <button
                type="button"
                aria-label={`Remove ${e.title}`}
                onClick={() => remove(e.id)}
                className="text-indigo-300 hover:text-white"
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}

      {suggestable.length > 0 && selected.length === 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[10px] uppercase tracking-wide text-gray-500">Suggested</span>
          {suggestable.slice(0, 6).map((e) => (
            <button
              key={e.id}
              type="button"
              onClick={() => add(e)}
              className="rounded-full border border-gray-300 px-2 py-0.5 text-xs text-gray-600 transition hover:border-indigo-500 hover:text-indigo-300 dark:border-gray-700 dark:text-gray-300"
            >
              + {e.title}
            </button>
          ))}
        </div>
      )}

      <div className="relative">
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onFocus={() => setOpen(true)}
          placeholder={placeholder}
          aria-label={label}
          className="w-full rounded-lg bg-gray-100 px-3 py-2 text-sm text-gray-900 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-indigo-500 dark:bg-gray-800 dark:text-white dark:placeholder-gray-500"
        />
        {open && (
          <div className="absolute z-10 mt-1 max-h-64 w-full overflow-auto rounded-lg border border-gray-300 bg-white shadow-lg dark:border-gray-700 dark:bg-gray-800">
            {loading && <p className="px-3 py-2 text-xs text-gray-500">Searching…</p>}
            {!loading && groups.length === 0 && (
              <p className="px-3 py-2 text-xs text-gray-500">
                {query ? "No matching articles." : "No wiki articles yet."}
              </p>
            )}
            {!loading &&
              groups.map(([type, entries]) => (
                <div key={type}>
                  <p className="sticky top-0 bg-gray-100 px-3 py-1 text-[10px] font-semibold uppercase tracking-wide text-gray-500 dark:bg-gray-900">
                    {typeLabel(type)}
                  </p>
                  {entries.map((e) => (
                    <button
                      key={e.id}
                      type="button"
                      onClick={() => add(e)}
                      className="block w-full px-3 py-1.5 text-left text-sm text-gray-700 transition hover:bg-indigo-600 hover:text-white dark:text-gray-300"
                    >
                      {e.title}
                    </button>
                  ))}
                </div>
              ))}
          </div>
        )}
      </div>
    </div>
  );
}
