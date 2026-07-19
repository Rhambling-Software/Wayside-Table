/**
 * RandomTableGenerator — GM Workbench random table generator (tool_id "random_table").
 *
 * The GM describes what the table is for (e.g. "urban encounters" or "wild
 * magic surge"), picks a die size, and optionally grounds it in existing lore
 * entries. The result is a roll table the GM can read straight from or land
 * into the wiki as a document via the reusable {@link WorkbenchResultActions}
 * row. Cloned from the {@link DescriptionGenerator} panel pattern (#141).
 */

import { useEffect, useState } from "react";
import { fetchLoreEntries } from "../api/campaigns.js";
import { generateWorkbenchTool } from "../api/workbench.js";
import WorkbenchResultActions from "./WorkbenchResultActions.jsx";

const DIE_SIZE_OPTIONS = [6, 12, 20];
const DEFAULT_DIE_SIZE = 6;

function buildMarkdownTable(entries) {
  const rows = entries.map((e) => `| ${e.roll} | ${e.text} |`);
  return ["| Roll | Result |", "| --- | --- |", ...rows].join("\n");
}

export default function RandomTableGenerator({ campaignId }) {
  const [prompt, setPrompt] = useState("");
  const [dieSize, setDieSize] = useState(DEFAULT_DIE_SIZE);
  const [entries, setEntries] = useState([]);
  const [checkedIds, setCheckedIds] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null); // { die_size, entries: [{ roll, text }] }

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
    if (!prompt.trim()) {
      setError("Enter a prompt to generate a table.");
      return;
    }
    setBusy(true);
    setResult(null);
    try {
      const params = { prompt: prompt.trim(), die_size: Number(dieSize) };
      const entryIds = Object.keys(checkedIds).filter((id) => checkedIds[id]);
      if (entryIds.length > 0) params.entry_ids = entryIds;
      const run = await generateWorkbenchTool(campaignId, "random_table", params);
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

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
      <div>
        <h2 className="text-sm font-semibold text-gray-900 dark:text-white">Random Table</h2>
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
          Generate a d6/d12/d20 roll table for encounters, complications,
          rumors on the road, or anything else you want to roll for at the
          table.
        </p>
      </div>

      <div className="space-y-3">
        <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
          Prompt
          <input
            aria-label="Prompt"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="e.g. urban encounters in the harbor district"
            className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </label>

        <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
          Die size
          <select
            aria-label="Die size"
            value={dieSize}
            onChange={(e) => setDieSize(Number(e.target.value))}
            className="w-24 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {DIE_SIZE_OPTIONS.map((n) => (
              <option key={n} value={n}>
                d{n}
              </option>
            ))}
          </select>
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
        <div className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-4 space-y-3">
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead>
                <tr className="text-xs text-gray-500 dark:text-gray-500">
                  <th className="py-1 pr-3">Roll</th>
                  <th className="py-1">Result</th>
                </tr>
              </thead>
              <tbody>
                {result.entries.map((e, idx) => (
                  <tr
                    key={idx}
                    className="border-t border-gray-200 dark:border-gray-800 align-top"
                  >
                    <td className="py-1.5 pr-3 font-medium text-gray-900 dark:text-white">
                      {e.roll}
                    </td>
                    <td className="py-1.5 text-gray-700 dark:text-gray-300">{e.text}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <WorkbenchResultActions
            campaignId={campaignId}
            text={buildMarkdownTable(result.entries)}
            defaultTitle={prompt}
            defaultEntryType="document"
          />
        </div>
      )}
    </section>
  );
}
