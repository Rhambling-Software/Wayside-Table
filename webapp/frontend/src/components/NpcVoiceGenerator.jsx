/**
 * NpcVoiceGenerator — GM Workbench NPC voice & mannerism cues (tool_id
 * "npc_voice", #155).
 *
 * Picks an existing npc wiki entry and generates a short list of voice/
 * mannerism cues a GM can read at the table to stay in character. Lands
 * through the shared {@link WorkbenchResultActions} row (save as lore /
 * append to the picked npc entry as a review draft / copy).
 */

import { useEffect, useState } from "react";
import { fetchLoreEntries } from "../api/campaigns.js";
import { generateWorkbenchTool } from "../api/workbench.js";
import WorkbenchResultActions from "./WorkbenchResultActions.jsx";

export default function NpcVoiceGenerator({ campaignId }) {
  const [entries, setEntries] = useState([]);
  const [entryId, setEntryId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null); // { cues: string[] }

  useEffect(() => {
    let aborted = false;
    fetchLoreEntries(campaignId)
      .then((data) => {
        if (aborted) return;
        const npcEntries = (data ?? []).filter((e) => e.entry_type === "npc");
        setEntries(npcEntries);
        setEntryId((prev) => prev || npcEntries[0]?.id || "");
      })
      .catch(() => {
        // The picker is optional — a load failure just leaves it empty.
      });
    return () => {
      aborted = true;
    };
  }, [campaignId]);

  const selectedEntry = entries.find((e) => e.id === entryId) || null;

  const handleGenerate = async () => {
    if (!entryId) return;
    setError(null);
    setBusy(true);
    setResult(null);
    try {
      const run = await generateWorkbenchTool(campaignId, "npc_voice", { entry_id: entryId });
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

  const formattedCues = result?.cues ? result.cues.map((c) => `- ${c}`).join("\n") : "";
  const entryTitle = selectedEntry?.title || "";
  const appendTarget = selectedEntry ? { entryId: selectedEntry.id, title: selectedEntry.title } : null;

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
      <div>
        <h2 className="text-sm font-semibold text-gray-900 dark:text-white">NPC Voice Cues</h2>
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
          Generate quick voice & mannerism cues for an existing NPC so you can
          drop into character at the table.
        </p>
      </div>

      {entries.length === 0 ? (
        <p className="text-xs text-gray-500 dark:text-gray-500">
          No NPC wiki entries yet — create one first.
        </p>
      ) : (
        <div className="space-y-3">
          <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
            NPC
            <select
              aria-label="NPC"
              value={entryId}
              onChange={(e) => setEntryId(e.target.value)}
              className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              {entries.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.title}
                </option>
              ))}
            </select>
          </label>

          <div className="flex justify-end">
            <button
              type="button"
              onClick={handleGenerate}
              disabled={busy || !entryId}
              className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
            >
              {busy ? "Generating…" : "Generate cues"}
            </button>
          </div>
        </div>
      )}

      {error && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
          {error}
        </p>
      )}

      {result && (
        <div className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-4 space-y-3">
          <ul className="list-disc list-inside space-y-1">
            {result.cues.map((cue, idx) => (
              <li key={idx} className="text-sm text-gray-700 dark:text-gray-300">
                {cue}
              </li>
            ))}
          </ul>
          <WorkbenchResultActions
            campaignId={campaignId}
            text={formattedCues}
            defaultTitle={`${entryTitle} — voice & mannerisms`}
            defaultEntryType="npc"
            appendTarget={appendTarget}
          />
        </div>
      )}
    </section>
  );
}
