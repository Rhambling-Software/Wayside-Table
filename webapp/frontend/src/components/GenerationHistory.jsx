/**
 * GenerationHistory — Prep generation scratchpad / history (#138).
 *
 * A minimal list of a campaign's past Prep tool runs. Each row shows its
 * tool, when it ran, and a status badge, with pin/unpin, delete, and a "Re-open"
 * action that hands the row back to the parent via `onReopen(result)` (the
 * parent loads its params/output back into the relevant tool). Filterable by
 * tool. The full two-pane Prep right-rail layout is #153; this is the
 * persistence surface that layer polls.
 */

import { useEffect, useMemo, useState } from "react";
import {
  fetchWorkbenchHistory,
  pinResult,
  unpinResult,
  deleteResult,
} from "../api/workbench.js";
import { toolLabel } from "../vocabulary.js";

const STATUS_BADGE = {
  pending: { label: "Pending", color: "text-amber-400" },
  ready: { label: "Ready", color: "text-emerald-400" },
  failed: { label: "Failed", color: "text-red-400" },
};

function StatusBadge({ status }) {
  const opt = STATUS_BADGE[status] ?? { label: status, color: "text-gray-400" };
  return <span className={`text-xs ${opt.color}`}>{opt.label}</span>;
}

export default function GenerationHistory({ campaignId, onReopen, refreshKey = 0 }) {
  const [results, setResults] = useState([]);
  const [toolFilter, setToolFilter] = useState("");
  const [error, setError] = useState(null);

  useEffect(() => {
    let aborted = false;
    fetchWorkbenchHistory(campaignId)
      .then((data) => { if (!aborted) setResults(data ?? []); })
      .catch((e) => { if (!aborted) setError(e.message); });
    return () => { aborted = true; };
    // `refreshKey` is bumped by the page when a run starts or finishes (#374).
    // This used to fetch once per mount, so the rail sat next to a panel the GM
    // had just watched produce a sheet and claimed there were no generations.
  }, [campaignId, refreshKey]);

  // Sorted by the label the GM reads, not by the id underneath it.
  const tools = useMemo(
    () =>
      Array.from(new Set(results.map((r) => r.tool_id))).sort((a, b) =>
        toolLabel(a).localeCompare(toolLabel(b)),
      ),
    [results],
  );
  const visible = toolFilter
    ? results.filter((r) => r.tool_id === toolFilter)
    : results;

  const handlePinToggle = async (result) => {
    setError(null);
    try {
      const updated = result.pinned
        ? await unpinResult(campaignId, result.id)
        : await pinResult(campaignId, result.id);
      setResults((prev) => prev.map((r) => (r.id === result.id ? updated : r)));
    } catch (e) { setError(e.message); }
  };

  const handleDelete = async (result) => {
    setError(null);
    try {
      await deleteResult(campaignId, result.id);
      setResults((prev) => prev.filter((r) => r.id !== result.id));
    } catch (e) { setError(e.message); }
  };

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-gray-900 dark:text-white">Generation History</h2>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
            Past tool runs. Pin the ones you want to keep — unpinned runs are cleared after 30 days.
          </p>
        </div>
        {tools.length > 0 && (
          <select
            aria-label="Filter by tool"
            value={toolFilter}
            onChange={(e) => setToolFilter(e.target.value)}
            className="shrink-0 rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1 text-xs text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            <option value="">All tools</option>
            {tools.map((t) => <option key={t} value={t}>{toolLabel(t)}</option>)}
          </select>
        )}
      </div>

      {error && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">{error}</p>
      )}

      {visible.length === 0 ? (
        <p className="text-xs text-gray-500 dark:text-gray-600">No generations yet.</p>
      ) : (
        <ul className="space-y-2">
          {visible.map((result) => (
            <li
              key={result.id}
              className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 px-3 py-2.5"
            >
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-2 min-w-0">
                  <span className="text-sm font-medium text-gray-900 dark:text-white truncate">{toolLabel(result.tool_id)}</span>
                  <StatusBadge status={result.status} />
                  {result.pinned && (
                    <span className="text-xs text-indigo-400" title="Pinned" aria-label="Pinned">📌</span>
                  )}
                </div>
                <time className="text-xs text-gray-500 dark:text-gray-500 shrink-0">
                  {new Date(result.created_at).toLocaleString()}
                </time>
              </div>
              <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1">
                <button
                  type="button"
                  onClick={() => onReopen?.(result)}
                  className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                >
                  Re-open
                </button>
                <button
                  type="button"
                  onClick={() => handlePinToggle(result)}
                  className="text-xs text-gray-500 hover:text-gray-300 transition"
                >
                  {result.pinned ? "Unpin" : "Pin"}
                </button>
                <button
                  type="button"
                  onClick={() => handleDelete(result)}
                  className="text-xs text-red-500 hover:text-red-400 transition"
                >
                  Delete
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
