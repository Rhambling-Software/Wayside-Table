/**
 * LootParcelGenerator — GM Workbench loot parcel generator (tool_id "loot_parcel").
 *
 * The GM describes a loot source (a defeated boss, a dungeon vault, a
 * merchant's stall) and optionally a party level/size, and gets back a small
 * parcel of items plus optional flavor text. Each item lands independently —
 * "Save as artifact" creates a wiki entry from it, "Add to ledger" drops it
 * straight into the campaign's loot ledger. Cloned from the
 * {@link DescriptionGenerator} panel pattern (#141).
 */

import { useState } from "react";
import { createLoreEntry } from "../api/campaigns.js";
import { createLoot } from "../api/loot.js";
import { generateWorkbenchTool } from "../api/workbench.js";

export default function LootParcelGenerator({ campaignId }) {
  const [source, setSource] = useState("");
  const [partyLevel, setPartyLevel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null); // { items: [...], flavor }
  const [rowBusy, setRowBusy] = useState(null); // `${action}:${idx}` | null
  const [rowStatus, setRowStatus] = useState({}); // idx -> { kind, msg }

  const handleGenerate = async () => {
    setError(null);
    if (!source.trim()) {
      setError("Enter a source for the loot parcel.");
      return;
    }
    setBusy(true);
    setResult(null);
    setRowStatus({});
    try {
      const params = { source: source.trim() };
      if (partyLevel.trim()) params.party_level = partyLevel.trim();
      const run = await generateWorkbenchTool(campaignId, "loot_parcel", params);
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

  const handleSaveArtifact = async (item, idx) => {
    setRowBusy(`artifact:${idx}`);
    setRowStatus((prev) => ({ ...prev, [idx]: null }));
    try {
      const body = `${item.notes || ""}\n\nEstimated value: ${item.est_value || "?"} ${
        item.currency || ""
      }`.trim();
      const entry = await createLoreEntry(campaignId, {
        entry_type: "artifact",
        title: item.name,
        body,
      });
      setRowStatus((prev) => ({
        ...prev,
        [idx]: { kind: "ok", msg: `Saved "${entry.title}" as an artifact.` },
      }));
    } catch (err) {
      setRowStatus((prev) => ({ ...prev, [idx]: { kind: "err", msg: err.message } }));
    } finally {
      setRowBusy(null);
    }
  };

  const handleAddToLedger = async (item, idx) => {
    setRowBusy(`ledger:${idx}`);
    setRowStatus((prev) => ({ ...prev, [idx]: null }));
    try {
      await createLoot(campaignId, {
        name: item.name,
        qty: item.qty,
        est_value: item.est_value,
        currency: item.currency,
        notes: item.notes,
      });
      setRowStatus((prev) => ({
        ...prev,
        [idx]: { kind: "ok", msg: "Added to loot ledger." },
      }));
    } catch (err) {
      setRowStatus((prev) => ({ ...prev, [idx]: { kind: "err", msg: err.message } }));
    } finally {
      setRowBusy(null);
    }
  };

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
      <div>
        <h2 className="text-sm font-semibold text-gray-900 dark:text-white">Loot Parcel</h2>
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
          Generate a parcel of loot from a source — a defeated foe, a vault, a
          merchant's stall — sized to the party if you tell it about them.
        </p>
      </div>

      <div className="space-y-3">
        <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
          Source
          <input
            aria-label="Source"
            value={source}
            onChange={(e) => setSource(e.target.value)}
            placeholder="e.g. the hoard of a young red dragon"
            className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </label>

        <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
          Party level / size (optional)
          <input
            aria-label="Party level"
            value={partyLevel}
            onChange={(e) => setPartyLevel(e.target.value)}
            placeholder="e.g. 4 players, level 6"
            className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </label>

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
        <div className="space-y-3">
          {result.flavor && (
            <p className="text-sm italic text-gray-700 dark:text-gray-300 whitespace-pre-wrap">
              {result.flavor}
            </p>
          )}
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead>
                <tr className="text-xs text-gray-500 dark:text-gray-500">
                  <th className="py-1 pr-3">Name</th>
                  <th className="py-1 pr-3">Qty</th>
                  <th className="py-1 pr-3">Value</th>
                  <th className="py-1 pr-3">Currency</th>
                  <th className="py-1 pr-3">Notes</th>
                  <th className="py-1" />
                </tr>
              </thead>
              <tbody>
                {result.items.map((item, idx) => {
                  const status = rowStatus[idx];
                  return (
                    <tr
                      key={idx}
                      className="border-t border-gray-200 dark:border-gray-800 align-top"
                    >
                      <td className="py-1.5 pr-3 font-medium text-gray-900 dark:text-white">
                        {item.name}
                      </td>
                      <td className="py-1.5 pr-3 text-gray-700 dark:text-gray-300">{item.qty}</td>
                      <td className="py-1.5 pr-3 text-gray-700 dark:text-gray-300">
                        {item.est_value}
                      </td>
                      <td className="py-1.5 pr-3 text-gray-700 dark:text-gray-300">
                        {item.currency}
                      </td>
                      <td className="py-1.5 pr-3 text-gray-500 dark:text-gray-400">
                        {item.notes}
                      </td>
                      <td className="py-1.5">
                        <div className="flex flex-col items-start gap-1">
                          <button
                            type="button"
                            onClick={() => handleSaveArtifact(item, idx)}
                            disabled={rowBusy !== null}
                            className="text-xs font-medium text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition"
                          >
                            {rowBusy === `artifact:${idx}` ? "Saving…" : "Save as artifact"}
                          </button>
                          <button
                            type="button"
                            onClick={() => handleAddToLedger(item, idx)}
                            disabled={rowBusy !== null}
                            className="text-xs font-medium text-gray-500 hover:text-gray-300 disabled:opacity-50 transition"
                          >
                            {rowBusy === `ledger:${idx}` ? "Adding…" : "Add to ledger"}
                          </button>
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
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
