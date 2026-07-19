/**
 * RumorGenerator — GM Workbench rumor mill generator (tool_id "rumor").
 *
 * Generates a batch of rumors (a mix of true, false, and distorted) the GM
 * can drop into a tavern scene or seed via NPCs, optionally grounded in
 * existing lore entries. Each rumor lands independently — "Add as plot
 * thread" seeds a rumored, GM-only plot thread from it, and "Copy" puts the
 * raw text on the clipboard. Cloned from the {@link DescriptionGenerator}
 * panel pattern (#141); see that file for the shared shape.
 */

import { useEffect, useState } from "react";
import { fetchLoreEntries } from "../api/campaigns.js";
import { createThread } from "../api/planning.js";
import { generateWorkbenchTool } from "../api/workbench.js";

const MIN_COUNT = 1;
const MAX_COUNT = 12;
const DEFAULT_COUNT = 5;
const TITLE_MAX_LEN = 120;

const TRUTH_BADGES = {
  true: { label: "True", color: "text-emerald-400" },
  distorted: { label: "Distorted", color: "text-amber-400" },
  false: { label: "False", color: "text-red-400" },
};

function truncate(text, maxLen) {
  if (text.length <= maxLen) return text;
  return `${text.slice(0, maxLen - 3).trimEnd()}...`;
}

export default function RumorGenerator({ campaignId }) {
  const [count, setCount] = useState(DEFAULT_COUNT);
  const [entries, setEntries] = useState([]);
  const [checkedIds, setCheckedIds] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null); // { rumors: [{ text, truth }] }
  const [rowBusy, setRowBusy] = useState(null); // `${action}:${idx}` | null
  const [rowStatus, setRowStatus] = useState({}); // idx -> { kind, msg }

  useEffect(() => {
    let aborted = false;
    fetchLoreEntries(campaignId)
      .then((data) => {
        if (!aborted) setEntries(data ?? []);
      })
      .catch(() => {
        // The lore-grounding picker is optional — a load failure just leaves it empty.
      });
    return () => {
      aborted = true;
    };
  }, [campaignId]);

  const toggleEntry = (id) => {
    setCheckedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const handleGenerate = async () => {
    setError(null);
    setBusy(true);
    setResult(null);
    setRowStatus({});
    try {
      const params = { count };
      const entryIds = Object.keys(checkedIds).filter((id) => checkedIds[id]);
      if (entryIds.length > 0) params.entry_ids = entryIds;
      const run = await generateWorkbenchTool(campaignId, "rumor", params);
      if (run.status === "failed") {
        setError(run.error || "Generation failed. Try again.");
      } else {
        setResult(run.output);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleAddThread = async (rumor, idx) => {
    setRowBusy(`thread:${idx}`);
    setRowStatus((prev) => ({ ...prev, [idx]: null }));
    try {
      await createThread(campaignId, {
        title: truncate(rumor.text, TITLE_MAX_LEN),
        notes: `Rumor (${rumor.truth}): ${rumor.text}`,
        status: "rumored",
        player_visible: false,
      });
      setRowStatus((prev) => ({
        ...prev,
        [idx]: { kind: "ok", msg: "Added as a plot thread." },
      }));
    } catch (err) {
      setRowStatus((prev) => ({ ...prev, [idx]: { kind: "err", msg: err.message } }));
    } finally {
      setRowBusy(null);
    }
  };

  const handleCopy = async (rumor, idx) => {
    setRowStatus((prev) => ({ ...prev, [idx]: null }));
    try {
      await navigator.clipboard.writeText(rumor.text);
      setRowStatus((prev) => ({ ...prev, [idx]: { kind: "ok", msg: "Copied to clipboard." } }));
    } catch {
      setRowStatus((prev) => ({
        ...prev,
        [idx]: { kind: "err", msg: "Couldn't copy to the clipboard." },
      }));
    }
  };

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
      <div>
        <h2 className="text-sm font-semibold text-gray-900 dark:text-white">Rumor Mill</h2>
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
          Generate a batch of tavern-ready rumors — some true, some false, some
          distorted — optionally grounded in your campaign lore.
        </p>
      </div>

      <div className="space-y-3">
        <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
          Count
          <input
            aria-label="Count"
            type="number"
            min={MIN_COUNT}
            max={MAX_COUNT}
            value={count}
            onChange={(e) => {
              const n = Number(e.target.value);
              setCount(Number.isNaN(n) ? DEFAULT_COUNT : n);
            }}
            className="w-24 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </label>

        {entries.length > 0 && (
          <fieldset className="space-y-1">
            <legend className="text-xs text-gray-500 dark:text-gray-500">
              Ground in existing lore (optional)
            </legend>
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              {entries.map((e) => (
                <label
                  key={e.id}
                  className="flex items-center gap-1.5 text-xs text-gray-700 dark:text-gray-300"
                >
                  <input
                    type="checkbox"
                    checked={Boolean(checkedIds[e.id])}
                    onChange={() => toggleEntry(e.id)}
                    className="accent-indigo-500"
                  />
                  {e.title}
                </label>
              ))}
            </div>
          </fieldset>
        )}

        <div className="flex justify-end">
          <button
            type="button"
            onClick={handleGenerate}
            disabled={busy}
            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
          >
            {busy ? "Generating…" : "Generate"}
          </button>
        </div>
      </div>

      {error && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
          {error}
        </p>
      )}

      {result && (
        <div className="space-y-2">
          {result.rumors.map((rumor, idx) => {
            const badge = TRUTH_BADGES[rumor.truth] ?? TRUTH_BADGES.distorted;
            const status = rowStatus[idx];
            return (
              <div
                key={idx}
                className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-3 space-y-2"
              >
                <div className="flex items-start gap-2">
                  <span className={`shrink-0 text-xs font-medium ${badge.color}`}>
                    {badge.label}
                  </span>
                  <p className="text-sm text-gray-700 dark:text-gray-300">{rumor.text}</p>
                </div>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <button
                    type="button"
                    onClick={() => handleAddThread(rumor, idx)}
                    disabled={rowBusy !== null}
                    className="text-xs font-medium text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition"
                  >
                    {rowBusy === `thread:${idx}` ? "Adding…" : "Add as plot thread"}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleCopy(rumor, idx)}
                    className="text-xs font-medium text-gray-500 hover:text-gray-300 transition"
                  >
                    Copy
                  </button>
                </div>
                {status && (
                  <p
                    className={`text-xs ${
                      status.kind === "ok" ? "text-emerald-400" : "text-red-400"
                    }`}
                  >
                    {status.msg}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
