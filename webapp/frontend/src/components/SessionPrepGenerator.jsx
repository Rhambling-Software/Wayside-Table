/**
 * SessionPrepGenerator — GM Workbench session prep sheet generator (#158).
 *
 * The first ASYNC (polling) Workbench tool. The GM picks an upcoming session
 * and generates a structured prep sheet — a strong start, a scene list,
 * secrets & clues, NPCs, and loose ends — via the generalized
 * `POST …/workbench/session_prep/generate` endpoint. Unlike the sync tools
 * (#141/#144/#147/#149), that call returns immediately with a `pending`
 * `GenerationResult` while the work runs in Celery; this panel polls
 * `GET …/workbench/history/{resultId}` on an interval until the run lands
 * `ready` or `failed`.
 *
 * The rendered sheet links any NPC whose name matches an existing wiki entry
 * (case-insensitive), and offers two save actions that write the formatted
 * sheet into the picked session's beat notes via the existing beat-notes
 * PATCH (#28) — append (kept alongside whatever's already there) or replace.
 *
 * Cloned from the {@link DescriptionGenerator} panel pattern (#141); see that
 * file for the shared shape this deviates from only for the polling.
 */

import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { fetchLoreEntries } from "../api/campaigns.js";
import { updateBeatNotes } from "../api/planning.js";
import { fetchWorkbenchResult, generateWorkbenchTool } from "../api/workbench.js";

const POLL_INTERVAL_MS = 1500;
const MAX_POLLS = 40;

const UPCOMING_STATUSES = ["proposed", "confirmed", "in_progress"];

/** Format a ready prep sheet into a plain-text/markdown block for beat notes. */
export function formatPrepSheet(output) {
  const sections = [`Strong start\n${output.strong_start || ""}`];

  if (output.scenes?.length) {
    sections.push(
      `Scenes\n${output.scenes.map((s, i) => `${i + 1}. ${s}`).join("\n")}`,
    );
  }
  if (output.secrets_and_clues?.length) {
    sections.push(
      `Secrets & clues\n${output.secrets_and_clues.map((s) => `- ${s}`).join("\n")}`,
    );
  }
  if (output.npcs?.length) {
    sections.push(
      `NPCs\n${output.npcs.map((n) => `- ${n.name}: ${n.note}`).join("\n")}`,
    );
  }
  if (output.loose_ends?.length) {
    sections.push(
      `Loose ends\n${output.loose_ends.map((s) => `- ${s}`).join("\n")}`,
    );
  }
  return sections.join("\n\n");
}

export default function SessionPrepGenerator({ campaignId, sessions }) {
  const [entries, setEntries] = useState([]);
  const [selectedId, setSelectedId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [output, setOutput] = useState(null);
  const [saveBusy, setSaveBusy] = useState(null); // "append" | "replace" | null
  const [saveStatus, setSaveStatus] = useState(null); // { kind, msg } | null
  const pollTimeoutRef = useRef(null);

  const upcomingSessions = sessions.filter((s) => UPCOMING_STATUSES.includes(s.status));

  useEffect(() => {
    let aborted = false;
    fetchLoreEntries(campaignId)
      .then((data) => {
        if (!aborted) setEntries(data ?? []);
      })
      .catch(() => {
        // The NPC->wiki linking is optional — a load failure just leaves it empty.
      });
    return () => {
      aborted = true;
    };
  }, [campaignId]);

  useEffect(() => {
    if (upcomingSessions.length > 0 && !selectedId) {
      setSelectedId(upcomingSessions[0].id);
    }
  }, [upcomingSessions.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const clearPoll = () => {
    if (pollTimeoutRef.current) {
      clearTimeout(pollTimeoutRef.current);
      pollTimeoutRef.current = null;
    }
  };

  useEffect(() => clearPoll, []);

  const pollResult = (resultId, attempt) => {
    fetchWorkbenchResult(campaignId, resultId)
      .then((res) => {
        if (res.status === "ready") {
          setOutput(res.output);
          setBusy(false);
        } else if (res.status === "failed") {
          setError(res.error || "Generation failed. Try again.");
          setBusy(false);
        } else if (attempt + 1 >= MAX_POLLS) {
          setError("Generation is taking longer than expected — check the history below shortly.");
          setBusy(false);
        } else {
          pollTimeoutRef.current = setTimeout(
            () => pollResult(resultId, attempt + 1),
            POLL_INTERVAL_MS,
          );
        }
      })
      .catch((err) => {
        setError(err.message);
        setBusy(false);
      });
  };

  const handleSessionChange = (id) => {
    clearPoll();
    setSelectedId(id);
    setOutput(null);
    setError(null);
    setSaveStatus(null);
    setBusy(false);
  };

  const handleGenerate = async () => {
    clearPoll();
    setError(null);
    setOutput(null);
    setSaveStatus(null);
    if (!selectedId) {
      setError("Pick a session to prep.");
      return;
    }
    setBusy(true);
    try {
      const run = await generateWorkbenchTool(campaignId, "session_prep", { session_id: selectedId });
      if (run.status === "ready") {
        setOutput(run.output);
        setBusy(false);
      } else if (run.status === "failed") {
        setError(run.error || "Generation failed. Try again.");
        setBusy(false);
      } else {
        pollTimeoutRef.current = setTimeout(() => pollResult(run.id, 0), POLL_INTERVAL_MS);
      }
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };

  const handleAppend = async () => {
    if (!output || !selectedId) return;
    setSaveBusy("append");
    setSaveStatus(null);
    try {
      const formatted = formatPrepSheet(output);
      const current = sessions.find((s) => s.id === selectedId)?.beat_notes || "";
      const next = current ? current + "\n\n" + formatted : formatted;
      await updateBeatNotes(campaignId, selectedId, next);
      setSaveStatus({ kind: "ok", msg: "Appended to beat notes." });
    } catch (err) {
      setSaveStatus({ kind: "err", msg: err.message });
    } finally {
      setSaveBusy(null);
    }
  };

  const handleReplace = async () => {
    if (!output || !selectedId) return;
    setSaveBusy("replace");
    setSaveStatus(null);
    try {
      const formatted = formatPrepSheet(output);
      await updateBeatNotes(campaignId, selectedId, formatted);
      setSaveStatus({ kind: "ok", msg: "Beat notes replaced." });
    } catch (err) {
      setSaveStatus({ kind: "err", msg: err.message });
    } finally {
      setSaveBusy(null);
    }
  };

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
      <div>
        <h2 className="text-sm font-semibold text-gray-900 dark:text-white">
          Session Prep Sheet
        </h2>
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
          Generate a structured prep sheet for an upcoming session — a strong
          start, scenes, secrets &amp; clues, NPCs, and loose ends — grounded
          in the session's beat notes and campaign lore.
        </p>
      </div>

      {upcomingSessions.length === 0 ? (
        <p className="text-xs text-gray-500 dark:text-gray-600">
          No upcoming sessions to prep.
        </p>
      ) : (
        <div className="space-y-3">
          <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
            Session
            <select
              aria-label="Session"
              value={selectedId}
              onChange={(e) => handleSessionChange(e.target.value)}
              className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              {upcomingSessions.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.title || "Untitled session"}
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
      )}

      {busy && (
        <p className="text-xs text-gray-500 dark:text-gray-500">
          Generating prep sheet… (this can take a moment)
        </p>
      )}

      {error && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
          {error}
        </p>
      )}

      {output && (
        <div className="space-y-4">
          <div className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-4 space-y-3">
            {output.strong_start && (
              <p className="text-sm font-medium italic text-gray-900 dark:text-white">
                {output.strong_start}
              </p>
            )}

            {output.scenes?.length > 0 && (
              <div>
                <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide">
                  Scenes
                </p>
                <ol className="list-decimal list-inside text-sm text-gray-700 dark:text-gray-300 space-y-1">
                  {output.scenes.map((scene, idx) => (
                    <li key={idx}>{scene}</li>
                  ))}
                </ol>
              </div>
            )}

            {output.secrets_and_clues?.length > 0 && (
              <div>
                <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide">
                  Secrets &amp; clues
                </p>
                <ul className="list-disc list-inside text-sm text-gray-700 dark:text-gray-300 space-y-1">
                  {output.secrets_and_clues.map((s, idx) => (
                    <li key={idx}>{s}</li>
                  ))}
                </ul>
              </div>
            )}

            {output.npcs?.length > 0 && (
              <div>
                <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide">
                  NPCs
                </p>
                <ul className="text-sm text-gray-700 dark:text-gray-300 space-y-1">
                  {output.npcs.map((npc, idx) => {
                    const entry = entries.find(
                      (e) => e.title.toLowerCase() === npc.name.toLowerCase(),
                    );
                    return (
                      <li key={idx}>
                        {entry ? (
                          <Link
                            to={`/campaigns/${campaignId}/wiki/${entry.id}`}
                            className="font-medium text-indigo-400 hover:text-indigo-300"
                          >
                            {npc.name}
                          </Link>
                        ) : (
                          <span className="font-medium text-gray-900 dark:text-white">
                            {npc.name}
                          </span>
                        )}
                        {npc.note && `: ${npc.note}`}
                      </li>
                    );
                  })}
                </ul>
              </div>
            )}

            {output.loose_ends?.length > 0 && (
              <div>
                <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide">
                  Loose ends
                </p>
                <ul className="list-disc list-inside text-sm text-gray-700 dark:text-gray-300 space-y-1">
                  {output.loose_ends.map((s, idx) => (
                    <li key={idx}>{s}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <button
                type="button"
                onClick={handleAppend}
                disabled={saveBusy !== null}
                className="text-xs font-medium text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition"
              >
                {saveBusy === "append" ? "Appending…" : "Append to beat notes"}
              </button>
              <button
                type="button"
                onClick={handleReplace}
                disabled={saveBusy !== null}
                className="text-xs font-medium text-gray-500 hover:text-gray-300 disabled:opacity-50 transition"
              >
                {saveBusy === "replace" ? "Replacing…" : "Replace beat notes"}
              </button>
            </div>
            {saveStatus && (
              <p
                className={`text-xs ${
                  saveStatus.kind === "ok" ? "text-emerald-400" : "text-red-400"
                }`}
              >
                {saveStatus.msg}
              </p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
