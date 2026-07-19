/**
 * SeriesTitleSuggester — GM Workbench per-occurrence recurring-series title
 * suggestions (#191).
 *
 * The GM picks an upcoming occurrence of a recurring session series and
 * generates title suggestions sourced from the previous occurrence's summary
 * via the generalized `POST …/workbench/series_titles/generate` endpoint.
 * Suggestions may come back empty (no prior summarised occurrence, or the
 * LLM is off) — that's not an error, just an empty list — so a manual
 * title/description entry is always available underneath as the fallback,
 * writing straight onto the occurrence via the existing session PATCH.
 */

import { useEffect, useState } from "react";
import { generateWorkbenchTool } from "../api/workbench.js";
import { updateSession } from "../api/sessions.js";

const UPCOMING_STATUSES = ["proposed", "confirmed", "in_progress"];

function occurrenceLabel(s) {
  const title = s.title || "Untitled session";
  return s.series_occurrence_date ? `${title} — ${s.series_occurrence_date}` : title;
}

export default function SeriesTitleSuggester({ campaignId, sessions }) {
  const [selectedId, setSelectedId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [suggestions, setSuggestions] = useState(null); // array | null
  const [rowBusy, setRowBusy] = useState(null); // "use:idx" | "manual" | null
  const [confirmation, setConfirmation] = useState(null);
  const [manualError, setManualError] = useState(null);
  const [manualTitle, setManualTitle] = useState("");
  const [manualDescription, setManualDescription] = useState("");

  const upcomingSeriesSessions = sessions.filter(
    (s) => s.series_id && UPCOMING_STATUSES.includes(s.status),
  );

  useEffect(() => {
    if (upcomingSeriesSessions.length > 0 && !selectedId) {
      setSelectedId(upcomingSeriesSessions[0].id);
    }
  }, [upcomingSeriesSessions.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleSessionChange = (id) => {
    setSelectedId(id);
    setSuggestions(null);
    setError(null);
    setConfirmation(null);
    setManualError(null);
    setManualTitle("");
    setManualDescription("");
  };

  const handleSuggest = async () => {
    if (!selectedId) return;
    setBusy(true);
    setError(null);
    setSuggestions(null);
    setConfirmation(null);
    try {
      const run = await generateWorkbenchTool(campaignId, "series_titles", {
        session_id: selectedId,
      });
      if (run.status === "failed") {
        setError(run.error || "Generation failed. Try again.");
      } else {
        setSuggestions(run.output?.suggestions ?? []);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleUseSuggestion = async (suggestion, idx) => {
    setRowBusy(`use:${idx}`);
    setConfirmation(null);
    try {
      await updateSession(selectedId, {
        title: suggestion.title,
        description: suggestion.description,
      });
      setConfirmation(`Titled this session ${suggestion.title}.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setRowBusy(null);
    }
  };

  const handleManualSave = async () => {
    setManualError(null);
    setConfirmation(null);
    if (!manualTitle.trim()) {
      setManualError("Give the session a title.");
      return;
    }
    setRowBusy("manual");
    try {
      await updateSession(selectedId, {
        title: manualTitle,
        description: manualDescription,
      });
      setConfirmation(`Titled this session ${manualTitle}.`);
    } catch (err) {
      setManualError(err.message);
    } finally {
      setRowBusy(null);
    }
  };

  if (upcomingSeriesSessions.length === 0) {
    return (
      <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
        <div>
          <h2 className="text-sm font-semibold text-gray-900 dark:text-white">
            Series Title Suggestions
          </h2>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
            Title the next occurrence of a recurring session from what just
            happened last time.
          </p>
        </div>
        <p className="text-xs text-gray-500 dark:text-gray-600">
          No upcoming recurring-series sessions to title.
        </p>
      </section>
    );
  }

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
      <div>
        <h2 className="text-sm font-semibold text-gray-900 dark:text-white">
          Series Title Suggestions
        </h2>
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
          Title the next occurrence of a recurring session from what just
          happened last time.
        </p>
      </div>

      <div className="space-y-3">
        <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
          Occurrence
          <select
            aria-label="Occurrence"
            value={selectedId}
            onChange={(e) => handleSessionChange(e.target.value)}
            className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {upcomingSeriesSessions.map((s) => (
              <option key={s.id} value={s.id}>
                {occurrenceLabel(s)}
              </option>
            ))}
          </select>
        </label>

        <div className="flex justify-end">
          <button
            type="button"
            onClick={handleSuggest}
            disabled={busy}
            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
          >
            {busy ? "Suggesting…" : "Suggest titles"}
          </button>
        </div>
      </div>

      {error && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
          {error}
        </p>
      )}

      {suggestions && suggestions.length > 0 && (
        <div className="space-y-2">
          {suggestions.map((s, idx) => (
            <div
              key={idx}
              className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-3 space-y-2"
            >
              <div>
                <p className="text-sm font-semibold text-gray-900 dark:text-white">
                  {s.title}
                </p>
                {s.description && (
                  <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                    {s.description}
                  </p>
                )}
              </div>
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => handleUseSuggestion(s, idx)}
                  disabled={rowBusy !== null}
                  className="text-xs font-medium text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition"
                >
                  {rowBusy === `use:${idx}` ? "Saving…" : "Use this title"}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {suggestions && suggestions.length === 0 && (
        <p className="text-xs text-gray-500 dark:text-gray-600">
          No suggestions yet — needs a previous summarised session. Enter a
          title manually below.
        </p>
      )}

      <div className="space-y-2 pt-2 border-t border-gray-200 dark:border-gray-800">
        <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
          Manual title
          <input
            aria-label="Manual title"
            value={manualTitle}
            onChange={(e) => setManualTitle(e.target.value)}
            placeholder="Session title"
            className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
          Manual description
          <textarea
            aria-label="Manual description"
            rows={2}
            value={manualDescription}
            onChange={(e) => setManualDescription(e.target.value)}
            placeholder="Optional description"
            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
          />
        </label>
        {manualError && (
          <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
            {manualError}
          </p>
        )}
        <div className="flex justify-end">
          <button
            type="button"
            onClick={handleManualSave}
            disabled={rowBusy !== null}
            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
          >
            {rowBusy === "manual" ? "Saving…" : "Save title"}
          </button>
        </div>
      </div>

      {confirmation && (
        <p className="rounded-lg bg-emerald-900/30 border border-emerald-800 px-3 py-2 text-xs text-emerald-300">
          {confirmation}
        </p>
      )}
    </section>
  );
}
