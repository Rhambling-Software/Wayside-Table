/**
 * DescriptionGenerator — GM Workbench read-aloud "boxed text" generator (#141).
 *
 * The first GM Workbench tool. The GM enters a subject (free text) and/or picks
 * an existing lore entry to describe, chooses a tone, and generates table-ready
 * read-aloud text (a one-line hook + a sensory paragraph) via the generalized
 * `POST …/workbench/description/generate` endpoint. The result lands with the
 * reusable {@link WorkbenchResultActions} row (save as lore / append to the
 * picked entry as a review draft / copy).
 *
 * Minimal by design: the full two-pane Workbench shell is #153; this panel is
 * surfaced on the GM planning page next to the #138 generation history.
 */

import { useEffect, useState } from "react";
import { fetchLoreEntries } from "../api/campaigns.js";
import { generateWorkbenchTool } from "../api/workbench.js";
import WorkbenchResultActions from "./WorkbenchResultActions.jsx";

const TONE_OPTIONS = [
  { value: "", label: "Default tone" },
  { value: "ominous", label: "Ominous" },
  { value: "mysterious", label: "Mysterious" },
  { value: "heroic", label: "Heroic" },
  { value: "grim horror", label: "Grim / horror" },
  { value: "melancholy", label: "Melancholy" },
  { value: "whimsical", label: "Whimsical" },
  { value: "tense", label: "Tense" },
  { value: "comedic", label: "Comedic" },
];

export default function DescriptionGenerator({ campaignId }) {
  const [subject, setSubject] = useState("");
  const [entryId, setEntryId] = useState("");
  const [tone, setTone] = useState("");
  const [entries, setEntries] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null); // { one_liner, paragraph }

  useEffect(() => {
    let aborted = false;
    fetchLoreEntries(campaignId)
      .then((data) => {
        if (!aborted) setEntries(data ?? []);
      })
      .catch(() => {
        // The entry picker is optional — a load failure just leaves it empty.
      });
    return () => {
      aborted = true;
    };
  }, [campaignId]);

  const selectedEntry = entries.find((e) => e.id === entryId) || null;

  const handleGenerate = async () => {
    setError(null);
    if (!subject.trim() && !entryId) {
      setError("Enter a subject or pick a lore entry to describe.");
      return;
    }
    setBusy(true);
    setResult(null);
    try {
      const params = {};
      if (subject.trim()) params.subject = subject.trim();
      if (entryId) params.entry_id = entryId;
      if (tone) params.tone = tone;
      const run = await generateWorkbenchTool(campaignId, "description", params);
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

  const saveTitle = subject.trim() || selectedEntry?.title || "";
  const appendTarget = selectedEntry
    ? { entryId: selectedEntry.id, title: selectedEntry.title }
    : null;

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
      <div>
        <h2 className="text-sm font-semibold text-gray-900 dark:text-white">
          Read-Aloud Description
        </h2>
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
          Generate table-ready boxed text for a place, person, object, or scene —
          sensory, second-person, ready to read to the players.
        </p>
      </div>

      <div className="space-y-3">
        <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
          Subject
          <input
            aria-label="Subject"
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            placeholder="e.g. a haunted fishing pier at dusk"
            className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </label>

        {entries.length > 0 && (
          <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
            Describe an existing wiki entry (optional)
            <select
              aria-label="Lore entry"
              value={entryId}
              onChange={(e) => setEntryId(e.target.value)}
              className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              <option value="">No entry — use the subject above</option>
              {entries.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.title}
                </option>
              ))}
            </select>
          </label>
        )}

        <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
          Tone
          <select
            aria-label="Tone"
            value={tone}
            onChange={(e) => setTone(e.target.value)}
            className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {TONE_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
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
        <div className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-4 space-y-3">
          {result.one_liner && (
            <p className="text-sm font-medium italic text-gray-900 dark:text-white">
              {result.one_liner}
            </p>
          )}
          {result.paragraph && (
            <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">
              {result.paragraph}
            </p>
          )}
          <WorkbenchResultActions
            campaignId={campaignId}
            text={result.paragraph}
            defaultTitle={saveTitle}
            appendTarget={appendTarget}
          />
        </div>
      )}
    </section>
  );
}
