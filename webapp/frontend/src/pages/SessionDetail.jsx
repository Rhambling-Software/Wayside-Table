/**
 * SessionDetail — detail page for a single game session.
 *
 * Displays session status, proposed time slots, and (for vote-mode proposed
 * sessions) an interactive VotingGrid where players register availability.
 *
 * GMs see additional controls:
 *   - Confirm tentative sessions (no slot selection needed)
 *   - Confirm vote-mode sessions by clicking "Confirm this slot" on the winner
 *   - Cancel any proposed session
 *   - Add/edit post-session notes
 *
 * Data is loaded sequentially: session first, then members + votes in parallel
 * (because the member list requires the campaign_id from the session).
 */

import React, { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useAuth } from "../hooks/useAuth.jsx";
import { fetchMembers } from "../api/campaigns.js";
import {
  approveAudio,
  cancelSession,
  completeSession,
  confirmSession,
  fetchAttendance,
  fetchMyNotes,
  generateNameOptions,
  fetchSession,
  fetchVotes,
  generateLoreProposals,
  retryAudio,
  saveCanonicalName,
  setAttendance as apiSetAttendance,
  updateSession,
  upsertMyNote,
} from "../api/sessions.js";
import DateTimePicker from "../components/DateTimePicker.jsx";
import VotingGrid from "../components/VotingGrid.jsx";
import NavBar from "../components/NavBar.jsx";

const MODE_LABELS = { vote: "Vote", direct: "Direct", tentative: "Tentative" };
const STATUS_CLASSES = {
  proposed:  "bg-blue-900/50 text-blue-300",
  confirmed: "bg-green-900/50 text-green-300",
  completed: "bg-gray-800 text-gray-400",
  cancelled: "bg-red-900/40 text-red-400",
};

function fmt(iso) {
  return new Date(iso).toLocaleString(undefined, {
    weekday: "short",
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Format a Date as YYYYMMDDTHHMMSSZ for Google Calendar URLs. */
function fmtGcal(date) {
  return date.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
}

function googleCalendarUrl(session) {
  const start = new Date(session.confirmed_time);
  const end = new Date(start.getTime() + 4 * 60 * 60 * 1000); // +4h default
  const params = new URLSearchParams({
    action: "TEMPLATE",
    text: session.title || "Game Session",
    dates: `${fmtGcal(start)}/${fmtGcal(end)}`,
    details: session.description || "",
  });
  return `https://calendar.google.com/calendar/render?${params.toString()}`;
}

const AUDIO_STATUS_LABELS = {
  processing: { label: "Processing…", cls: "bg-yellow-900/50 text-yellow-300" },
  ready:      { label: "Ready for review", cls: "bg-blue-900/50 text-blue-300" },
  failed:     { label: "Processing failed", cls: "bg-red-900/50 text-red-300" },
  trashed:    { label: "Approved (in trash)", cls: "bg-gray-800 text-gray-400" },
  approved:   { label: "Approved", cls: "bg-green-900/50 text-green-300" },
};

const LORE_STATUS_LABELS = {
  pending:    { label: "Lore generation queued…",      cls: "bg-amber-900/50 text-amber-300" },
  extracting: { label: "Extracting lore candidates…",  cls: "bg-amber-900/50 text-amber-300" },
  matching:   { label: "Matching against wiki…",       cls: "bg-amber-900/50 text-amber-300" },
  ready:      { label: "Lore proposals ready",         cls: "bg-emerald-900/50 text-emerald-300" },
  failed:     { label: "Lore generation failed",       cls: "bg-red-900/50 text-red-300" },
};

const LORE_STATUS_IN_PROGRESS = new Set(["pending", "extracting", "matching"]);

const NAME_CATEGORY_OPTIONS = [
  { value: "player_character", label: "Player Character" },
  { value: "npc",              label: "NPC" },
  { value: "settlement",       label: "Settlement" },
  { value: "country",          label: "Country" },
  { value: "geography",        label: "Geography" },
  { value: "organization",     label: "Organization" },
  { value: "deity",            label: "Deity" },
  { value: "business",         label: "Business" },
  { value: "historical_event", label: "Historical Event" },
  { value: "artifact",         label: "Artifact" },
  { value: "creature",         label: "Creature" },
  { value: "concept",          label: "Concept" },
  { value: "document",         label: "Document" },
];

function AudioStatusSection({ session, isGm, onAction }) {
  const [transcriptOpen, setTranscriptOpen] = useState(false);
  const [busy, setBusy] = useState(null); // "approve" | "retry" | "lore" | "save"
  const [actionError, setActionError] = useState(null);
  const [editingSummary, setEditingSummary] = useState(false);
  const [summaryDraft, setSummaryDraft] = useState("");
  const [editingTranscript, setEditingTranscript] = useState(false);
  const [transcriptDraft, setTranscriptDraft] = useState("");

  const status = session.audio_processing_status;
  const hasAudioData = status || session.summary || session.transcript;
  const showForGm = isGm && ["confirmed", "in_progress", "completed"].includes(session.status);
  if (!hasAudioData && !showForGm) return null;

  const statusMeta = AUDIO_STATUS_LABELS[status] ?? null;

  const handleApprove = async () => {
    if (!confirm("Approve the transcript? The audio file will be moved to trash (recoverable for 7 days).")) return;
    setBusy("approve");
    setActionError(null);
    try {
      await approveAudio(session.id);
      onAction();
    } catch (e) {
      setActionError(e.message);
    } finally {
      setBusy(null);
    }
  };

  const handleRetry = async () => {
    setBusy("retry");
    setActionError(null);
    try {
      await retryAudio(session.id);
      onAction();
    } catch (e) {
      setActionError(e.message);
    } finally {
      setBusy(null);
    }
  };

  const handleGenerateLore = async () => {
    setBusy("lore");
    setActionError(null);
    try {
      await generateLoreProposals(session.id);
      onAction(); // refresh session so lore_generation_status updates
    } catch (e) {
      setActionError(e.message);
    } finally {
      setBusy(null);
    }
  };

  const handleSaveEdit = async (field, value, onDone) => {
    setBusy("save");
    setActionError(null);
    try {
      await updateSession(session.id, { [field]: value });
      onDone();
      onAction();
    } catch (e) {
      setActionError(e.message);
    } finally {
      setBusy(null);
    }
  };

  const counts = session.transcript_feedback_counts;
  const hasFeedback = counts && (counts.accurate + counts.issues + counts.wrong > 0);

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">Recording & Transcript</h3>
        <div className="flex items-center gap-2 flex-wrap">
          {isGm && (
            <Link
              to={`/sessions/${session.id}/recording`}
              className="rounded-lg border border-gray-300 dark:border-gray-700 px-2.5 py-0.5 text-xs text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500 hover:text-gray-900 dark:hover:text-white transition"
            >
              Dashboard →
            </Link>
          )}
          {statusMeta && (
            <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${statusMeta.cls}`}>
              {statusMeta.label}
            </span>
          )}
          {session.transcript_updated_at && (
            <span className="text-xs text-gray-500 dark:text-gray-600">
              {new Date(session.transcript_updated_at).toLocaleString(undefined, {
                month: "short", day: "numeric", year: "numeric",
                hour: "2-digit", minute: "2-digit",
              })}
            </span>
          )}
        </div>
      </div>

      {actionError && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
          {actionError}
        </p>
      )}

      {session.lore_generation_status && (() => {
        const loreMeta = LORE_STATUS_LABELS[session.lore_generation_status];
        return (
          <div className="flex items-center gap-3 flex-wrap">
            {loreMeta && (
              <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${loreMeta.cls}`}>
                {loreMeta.label}
              </span>
            )}
            {session.lore_generation_status === "ready" && (
              <Link
                to={`/campaigns/${session.campaign_id}/lore`}
                className="text-xs text-emerald-400 underline hover:text-emerald-300"
              >
                Review proposals →
              </Link>
            )}
            {session.lore_generation_status === "failed" && session.lore_generation_error && (
              <span className="text-xs text-red-400">{session.lore_generation_error}</span>
            )}
          </div>
        );
      })()}

      {/* Error details for failed state */}
      {status === "failed" && session.audio_processing_error && (
        <p className="text-xs text-red-400 bg-red-900/20 rounded-lg px-3 py-2">
          Error: {session.audio_processing_error}
        </p>
      )}

      {/* Feedback tally — GM only, shown when ready */}
      {isGm && status === "ready" && hasFeedback && (
        <div className="flex items-center gap-4 text-sm">
          <span className="text-xs text-gray-500 dark:text-gray-500 uppercase tracking-wide font-medium">Party feedback:</span>
          <span title="Accurate">👍 {counts.accurate}</span>
          <span title="Minor issues">⚠️ {counts.issues}</span>
          <span title="Inaccurate">❌ {counts.wrong}</span>
        </div>
      )}

      {/* GM actions */}
      {isGm && (
        <div className="flex gap-2 flex-wrap">
          {status === "ready" && (
            <button
              onClick={handleApprove}
              disabled={busy === "approve"}
              className="rounded-lg bg-green-700 px-3 py-1.5 text-xs font-medium hover:bg-green-600 disabled:opacity-50 transition"
            >
              {busy === "approve" ? "Approving…" : "Approve transcript"}
            </button>
          )}
          {status === "failed" && (
            <button
              onClick={handleRetry}
              disabled={busy === "retry"}
              className="rounded-lg bg-yellow-700 px-3 py-1.5 text-xs font-medium hover:bg-yellow-600 disabled:opacity-50 transition"
            >
              {busy === "retry" ? "Queuing…" : "Retry processing"}
            </button>
          )}
          {(session.summary || session.transcript) &&
            !LORE_STATUS_IN_PROGRESS.has(session.lore_generation_status) && (
            <button
              onClick={handleGenerateLore}
              disabled={busy === "lore"}
              className="rounded-lg border border-amber-700 px-3 py-1.5 text-xs font-medium text-amber-300 hover:border-amber-600 hover:bg-amber-950/40 disabled:opacity-50 transition"
            >
              {busy === "lore"
                ? "Queuing…"
                : session.lore_generation_status
                ? "Re-run lore generation"
                : "Generate lore proposals"}
            </button>
          )}
        </div>
      )}

      {/* Summary — visible to all members when present; GMs can always add/edit */}
      {(session.summary || showForGm) && (
        <div>
          <div className="flex items-center justify-between mb-2">
            <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide">
              Session Summary
            </p>
            {isGm && !editingSummary && (
              <button
                onClick={() => { setSummaryDraft(session.summary || ""); setEditingSummary(true); }}
                className="text-xs text-gray-500 hover:text-gray-300 transition"
              >
                {session.summary ? "Edit" : "Add summary"}
              </button>
            )}
          </div>
          {editingSummary ? (
            <div className="space-y-2">
              <textarea
                value={summaryDraft}
                onChange={(e) => setSummaryDraft(e.target.value)}
                rows={10}
                placeholder="Write a summary of what happened this session…"
                className="w-full rounded-lg bg-gray-800 border border-gray-700 px-3 py-2 text-sm text-gray-200 font-sans resize-y focus:outline-none focus:border-blue-500"
              />
              <div className="flex gap-2">
                <button
                  onClick={() => handleSaveEdit("summary", summaryDraft, () => setEditingSummary(false))}
                  disabled={busy === "save"}
                  className="rounded-lg bg-blue-700 px-3 py-1.5 text-xs font-medium hover:bg-blue-600 disabled:opacity-50 transition"
                >
                  {busy === "save" ? "Saving…" : "Save"}
                </button>
                <button
                  onClick={() => setEditingSummary(false)}
                  disabled={busy === "save"}
                  className="rounded-lg border border-gray-700 px-3 py-1.5 text-xs font-medium text-gray-400 hover:text-gray-200 disabled:opacity-50 transition"
                >
                  Cancel
                </button>
              </div>
            </div>
          ) : session.summary ? (
            <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{session.summary}</p>
          ) : (
            <p className="text-sm text-gray-500 dark:text-gray-600 italic">No summary yet.</p>
          )}
        </div>
      )}

      {/* Full transcript — GM only */}
      {session.transcript && (
        <div>
          <div className="flex items-center justify-between">
            <button
              onClick={() => setTranscriptOpen((o) => !o)}
              className="flex items-center gap-1.5 text-xs text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 transition"
            >
              <span>{transcriptOpen ? "▾" : "▸"}</span>
              {transcriptOpen ? "Hide full transcript" : "Show full transcript"}
            </button>
            {isGm && status === "ready" && transcriptOpen && !editingTranscript && (
              <button
                onClick={() => { setTranscriptDraft(session.transcript); setEditingTranscript(true); }}
                className="text-xs text-gray-500 hover:text-gray-300 transition"
              >
                Edit
              </button>
            )}
          </div>
          {transcriptOpen && (
            editingTranscript ? (
              <div className="mt-3 space-y-2">
                <textarea
                  value={transcriptDraft}
                  onChange={(e) => setTranscriptDraft(e.target.value)}
                  rows={20}
                  className="w-full rounded-lg bg-gray-900 border border-gray-700 px-3 py-2 text-xs text-gray-300 font-mono resize-y focus:outline-none focus:border-blue-500"
                />
                <div className="flex gap-2">
                  <button
                    onClick={() => handleSaveEdit("transcript", transcriptDraft, () => setEditingTranscript(false))}
                    disabled={busy === "save"}
                    className="rounded-lg bg-blue-700 px-3 py-1.5 text-xs font-medium hover:bg-blue-600 disabled:opacity-50 transition"
                  >
                    {busy === "save" ? "Saving…" : "Save"}
                  </button>
                  <button
                    onClick={() => setEditingTranscript(false)}
                    disabled={busy === "save"}
                    className="rounded-lg border border-gray-700 px-3 py-1.5 text-xs font-medium text-gray-400 hover:text-gray-200 disabled:opacity-50 transition"
                  >
                    Cancel
                  </button>
                </div>
              </div>
            ) : (
              <pre className="mt-3 text-xs text-gray-600 dark:text-gray-400 whitespace-pre-wrap font-mono bg-gray-200/40 dark:bg-gray-800/60 rounded-lg p-4 overflow-x-auto">
                {session.transcript}
              </pre>
            )
          )}
        </div>
      )}
    </section>
  );
}

function NameGeneratorSection({ session, isGm, onSessionUpdate }) {
  const [category, setCategory] = useState("npc");
  const [prompt, setPrompt] = useState("");
  const [options, setOptions] = useState([]); // [{name, description}]
  const [generatedCategory, setGeneratedCategory] = useState("npc");
  const [generatedPrompt, setGeneratedPrompt] = useState("");
  const [editingDesc, setEditingDesc] = useState({}); // {[name]: string} — inline edited descriptions
  const [busy, setBusy] = useState(null); // "generate" | "reroll:{name}" | "select:{name}"
  const [error, setError] = useState(null);
  const [message, setMessage] = useState(null);

  if (!isGm) return null;

  const handleGenerate = async (e) => {
    e.preventDefault();
    setBusy("generate");
    setError(null);
    setMessage(null);
    setEditingDesc({});
    try {
      const result = await generateNameOptions(session.id, {
        category,
        prompt: prompt.trim() || null,
        count: 6,
      });
      setGeneratedCategory(category);
      setGeneratedPrompt(prompt.trim());
      setOptions(result.options ?? []);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  };

  const handleRerollDescription = async (opt) => {
    const key = `reroll:${opt.name}`;
    setBusy(key);
    setError(null);
    try {
      const result = await generateNameOptions(session.id, {
        category: generatedCategory,
        prompt: `Generate a description for: ${opt.name}. ${generatedPrompt || ""}`.trim(),
        count: 1,
      });
      const refreshed = result.options?.[0];
      if (refreshed) {
        setOptions((prev) =>
          prev.map((o) => (o.name === opt.name ? { ...o, description: refreshed.description } : o))
        );
        setEditingDesc((prev) => {
          const next = { ...prev };
          delete next[opt.name];
          return next;
        });
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  };

  const handleSelect = async (opt) => {
    const key = `select:${opt.name}`;
    setBusy(key);
    setError(null);
    setMessage(null);
    const description = editingDesc[opt.name] ?? opt.description ?? "";
    try {
      const updated = await saveCanonicalName(session.id, {
        category: generatedCategory,
        prompt: generatedPrompt || null,
        selected_name: opt.name,
        selected_description: description,
        options: options.map((o) => ({
          name: o.name,
          description: editingDesc[o.name] ?? o.description ?? "",
        })),
      });
      onSessionUpdate(updated);
      setMessage(
        `Saved "${opt.name}" and added it to the campaign lore.`
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
      <div>
        <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">Name Generator</h3>
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
          Generate options for any lore category. Leave the prompt blank for random suggestions. Selecting a name adds it to the campaign lore automatically.
        </p>
      </div>

      {error && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
          {error}
        </p>
      )}

      {message && (
        <p className="rounded-lg bg-emerald-900/30 border border-emerald-800 px-3 py-2 text-xs text-emerald-300">
          {message}
        </p>
      )}

      <form onSubmit={handleGenerate} className="space-y-3">
        <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
          Type
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {NAME_CATEGORY_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        <textarea
          rows={2}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="Optional — describe what needs a name, e.g. 'smuggler cove outside the capital' or leave blank for random suggestions."
          className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
        />
        <div className="flex justify-end">
          <button
            type="submit"
            disabled={busy === "generate"}
            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
          >
            {busy === "generate" ? "Generating…" : "Generate Options"}
          </button>
        </div>
      </form>

      {options.length > 0 && (
        <div className="space-y-3">
          <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide">
            Suggestions
          </p>
          <div className="space-y-3">
            {options.map((opt) => {
              const descValue = editingDesc[opt.name] ?? opt.description ?? "";
              const isRerolling = busy === `reroll:${opt.name}`;
              const isSelecting = busy === `select:${opt.name}`;
              return (
                <div
                  key={opt.name}
                  className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-3 space-y-2"
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-sm font-medium text-gray-900 dark:text-white">{opt.name}</span>
                    <button
                      type="button"
                      onClick={() => handleSelect(opt)}
                      disabled={Boolean(busy)}
                      className="shrink-0 rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                    >
                      {isSelecting ? "Saving…" : "Use this name"}
                    </button>
                  </div>
                  <textarea
                    rows={3}
                    value={descValue}
                    onChange={(e) =>
                      setEditingDesc((prev) => ({ ...prev, [opt.name]: e.target.value }))
                    }
                    className="w-full rounded bg-gray-100 dark:bg-gray-900 px-2 py-1.5 text-xs text-gray-700 dark:text-gray-300 placeholder-gray-400 focus:outline-none focus:ring-1 focus:ring-indigo-500 resize-none"
                  />
                  <div className="flex justify-end">
                    <button
                      type="button"
                      onClick={() => handleRerollDescription(opt)}
                      disabled={Boolean(busy)}
                      className="text-xs text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition"
                    >
                      {isRerolling ? "Re-rolling…" : "Re-roll description"}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      <div className="space-y-2">
        <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide">
          Canonical Names For This Session
        </p>
        {session.canonical_names?.length ? (
          <ul className="space-y-2">
            {session.canonical_names.map((entry) => (
              <li
                key={`${entry.category}-${entry.prompt}-${entry.selected_name}`}
                className="rounded-lg bg-gray-200/40 dark:bg-gray-800/60 px-3 py-2"
              >
                <p className="text-sm text-gray-900 dark:text-white">
                  <span className="font-medium">{entry.selected_name}</span>
                  <span className="ml-2 text-xs uppercase tracking-wide text-gray-500 dark:text-gray-500">
                    {NAME_CATEGORY_OPTIONS.find((o) => o.value === entry.category)?.label ?? entry.category}
                  </span>
                </p>
                {entry.prompt && (
                  <p className="mt-0.5 text-xs text-gray-500 dark:text-gray-500">{entry.prompt}</p>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-gray-500 dark:text-gray-600">No canonical names saved yet.</p>
        )}
      </div>
    </section>
  );
}


export default function SessionDetail() {
  const { id } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();

  const [session, setSession] = useState(null);
  const [members, setMembers] = useState([]);
  const [votes, setVotes] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [actionError, setActionError] = useState(null);

  // GM session-notes form (stored on the session object)
  const [editingNotes, setEditingNotes] = useState(false);
  const [notes, setNotes] = useState("");
  const [savingNotes, setSavingNotes] = useState(false);

  // GM inline-edit form (title / description)
  const [editingSession, setEditingSession] = useState(false);
  const [editForm, setEditForm] = useState({ title: "", description: "" });
  const [savingSession, setSavingSession] = useState(false);

  // Reschedule form (confirmed sessions only)
  const [editingTime, setEditingTime] = useState(false);
  const [rescheduleTime, setRescheduleTime] = useState("");
  const [savingTime, setSavingTime] = useState(false);

  // Per-user notes (one private, one public for GMs)
  const [myNotes, setMyNotes] = useState([]);
  const [editingPrivate, setEditingPrivate] = useState(false);
  const [privateInput, setPrivateInput] = useState("");
  const [savingPrivate, setSavingPrivate] = useState(false);
  const [editingPublic, setEditingPublic] = useState(false);
  const [publicInput, setPublicInput] = useState("");
  const [savingPublic, setSavingPublic] = useState(false);

  // Attendance (completed sessions, GM only)
  const [attendance, setAttendance] = useState([]);
  const [attendanceBusy, setAttendanceBusy] = useState(null); // user_id being updated

  const isGm = members.some((m) => m.user_id === user?.id && m.role === "gm");

  useEffect(() => {
    fetchSession(id)
      .then((s) => {
        setSession(s);
        setNotes(s.session_notes ?? "");
        setEditForm({ title: s.title ?? "", description: s.description ?? "" });
        return Promise.all([fetchMembers(s.campaign_id), fetchVotes(s.id), fetchMyNotes(s.id)]);
      })
      .then(([m, v, notes]) => {
        setMembers(m);
        setVotes(v);
        setMyNotes(notes ?? []);
        const priv = (notes ?? []).find((n) => n.visibility === "private");
        const pub = (notes ?? []).find((n) => n.visibility === "public");
        setPrivateInput(priv?.content ?? "");
        setPublicInput(pub?.content ?? "");
        return fetchAttendance(id).catch(() => []);
      })
      .then((att) => {
        setAttendance(att ?? []);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [id]);

  // Auto-refresh session every 5 s while the audio pipeline is processing
  useEffect(() => {
    if (session?.audio_processing_status !== "processing") return;
    const interval = setInterval(() => {
      fetchSession(id).then(setSession).catch(() => {});
    }, 5000);
    return () => clearInterval(interval);
  }, [id, session?.audio_processing_status]);

  // Auto-refresh session every 5 s while lore generation is pending
  useEffect(() => {
    if (!LORE_STATUS_IN_PROGRESS.has(session?.lore_generation_status)) return;
    const interval = setInterval(() => {
      fetchSession(id).then(setSession).catch(() => {});
    }, 5000);
    return () => clearInterval(interval);
  }, [id, session?.lore_generation_status]);

  const handleConfirm = async (slotId = null) => {
    // slotId is null for tentative sessions; for vote-mode the GM passes the winning slot.
    setActionError(null);
    try {
      const updated = await confirmSession(id, slotId);
      setSession(updated);
    } catch (e) {
      setActionError(e.message);
    }
  };

  const handleCancel = async () => {
    if (!confirm("Cancel this session?")) return;
    setActionError(null);
    try {
      await cancelSession(id);
      navigate(`/campaigns/${session.campaign_id}`);
    } catch (e) {
      setActionError(e.message);
    }
  };

  const handleComplete = async () => {
    if (!confirm("Mark this session as completed?")) return;
    setActionError(null);
    try {
      const updated = await completeSession(id);
      setSession(updated);
    } catch (e) {
      setActionError(e.message);
    }
  };

  const handleSaveNotes = async (e) => {
    e.preventDefault();
    setSavingNotes(true);
    try {
      const updated = await updateSession(id, { session_notes: notes });
      setSession(updated);
      setEditingNotes(false);
    } catch (e) {
      setActionError(e.message);
    } finally {
      setSavingNotes(false);
    }
  };

  const handleSaveSession = async (e) => {
    e.preventDefault();
    setSavingSession(true);
    try {
      const updated = await updateSession(id, {
        title: editForm.title || null,
        description: editForm.description || null,
      });
      setSession(updated);
      setEditingSession(false);
    } catch (e) {
      setActionError(e.message);
    } finally {
      setSavingSession(false);
    }
  };

  const handleReschedule = async (e) => {
    e.preventDefault();
    if (!rescheduleTime) return;
    setSavingTime(true);
    try {
      const updated = await updateSession(id, {
        reschedule_time: new Date(rescheduleTime).toISOString(),
      });
      setSession(updated);
      setEditingTime(false);
      setRescheduleTime("");
    } catch (e) {
      setActionError(e.message);
    } finally {
      setSavingTime(false);
    }
  };

  const handleSaveNote = async (visibility, content, setSaving, setEditing) => {
    setSaving(true);
    try {
      const saved = await upsertMyNote(id, content, visibility);
      setMyNotes((prev) => {
        const next = prev.filter((n) => n.visibility !== visibility);
        return [...next, saved];
      });
      setEditing(false);
    } catch (e) {
      setActionError(e.message);
    } finally {
      setSaving(false);
    }
  };

  const handleToggleAttendance = async (userId, currentAttended) => {
    setAttendanceBusy(userId);
    try {
      const updated = await apiSetAttendance(id, userId, !currentAttended);
      setAttendance((prev) =>
        prev.map((a) => (a.user_id === userId ? { ...a, attended: updated.attended } : a))
      );
    } catch (e) {
      setActionError(e.message);
    } finally {
      setAttendanceBusy(null);
    }
  };

  if (loading) {
    return (
      <div className="flex h-screen items-center justify-center bg-white dark:bg-gray-950">
        <p className="text-gray-500">Loading…</p>
      </div>
    );
  }

  if (error || !session) {
    return (
      <div className="flex h-screen flex-col items-center justify-center bg-white dark:bg-gray-950 gap-4">
        <p className="text-red-400">{error ?? "Session not found."}</p>
        <Link to="/dashboard" className="text-sm text-indigo-400 hover:underline">
          Back to dashboard
        </Link>
      </div>
    );
  }

  // Derived booleans used to control which UI sections and GM actions are visible
  const isProposed = session.status === "proposed";
  const isConfirmed = session.status === "confirmed";
  const isScheduled = ["confirmed", "in_progress", "completed"].includes(session.status);
  const isVote = session.scheduling_mode === "vote";
  const isTentative = session.scheduling_mode === "tentative";

  return (
    <div className="min-h-screen bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      {/* Header */}
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Link to={`/campaigns/${session.campaign_id}`} className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition text-sm">
            ← Campaign
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <span className="font-semibold">{session.title ?? "Untitled Session"}</span>
        </div>
        <NavBar />
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6">
        {actionError && (
          <p className="mb-6 rounded-lg bg-red-900/40 border border-red-800 px-4 py-2 text-sm text-red-300">
            {actionError}
          </p>
        )}

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[320px_minmax(0,1fr)] xl:grid-cols-[320px_minmax(0,1fr)_300px] items-start">

          {/* ── LEFT RAIL ────────────────────────────────────────────────── */}
          <div className="space-y-6 lg:sticky lg:top-6">
            {/* Session header card */}
            <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
              {editingSession ? (
                <form onSubmit={handleSaveSession} className="space-y-3">
                  <input
                    placeholder="Session title (optional)"
                    value={editForm.title}
                    onChange={(e) => setEditForm((f) => ({ ...f, title: e.target.value }))}
                    className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                  <textarea
                    placeholder="Description (optional)"
                    rows={2}
                    value={editForm.description}
                    onChange={(e) => setEditForm((f) => ({ ...f, description: e.target.value }))}
                    className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
                  />
                  <div className="flex gap-2 justify-end">
                    <button type="button" onClick={() => setEditingSession(false)} className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition">Cancel</button>
                    <button type="submit" disabled={savingSession} className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition">{savingSession ? "Saving…" : "Save"}</button>
                  </div>
                </form>
              ) : (
                <>
                  <div className="flex items-start justify-between gap-4">
                    <div className="flex-1">
                      <h2 className="text-xl font-bold">{session.title ?? "Untitled Session"}</h2>
                      {session.description && (
                        <p className="mt-2 text-sm text-gray-700 dark:text-gray-300">{session.description}</p>
                      )}
                    </div>
                    <div className="flex flex-col items-end gap-2 shrink-0">
                      <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${STATUS_CLASSES[session.status]}`}>
                        {session.status.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())}
                      </span>
                      <span className="rounded-full bg-gray-200 dark:bg-gray-800 px-2.5 py-0.5 text-xs text-gray-600 dark:text-gray-400">
                        {MODE_LABELS[session.scheduling_mode]}
                      </span>
                    </div>
                  </div>

                  {/* Confirmed time */}
                  {session.confirmed_time && (
                    <p className="mt-4 text-sm text-green-300 font-medium">
                      {isScheduled ? "Confirmed:" : "Tentative:"} {fmt(session.confirmed_time)}
                    </p>
                  )}

                  {/* Reschedule form (confirmed or in-progress sessions) */}
                  {isGm && (isConfirmed || session.status === "in_progress") && (
                    <div className="mt-3">
                      {editingTime ? (
                        <form onSubmit={handleReschedule} className="flex items-center gap-2 flex-wrap">
                          <DateTimePicker
                            value={rescheduleTime}
                            onChange={setRescheduleTime}
                          />
                          <button type="submit" disabled={savingTime} className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition">{savingTime ? "…" : "Reschedule"}</button>
                          <button type="button" onClick={() => setEditingTime(false)} className="text-xs text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 transition">Cancel</button>
                        </form>
                      ) : (
                        <button onClick={() => setEditingTime(true)} className="text-xs text-indigo-400 hover:text-indigo-300 transition">Reschedule</button>
                      )}
                    </div>
                  )}

                  {/* GM actions */}
                  {isGm && (
                    <div className="mt-4 flex gap-2 flex-wrap">
                      <button
                        onClick={() => setEditingSession(true)}
                        className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition"
                      >
                        Edit
                      </button>
                      {isProposed && isTentative && (
                        <button
                          onClick={() => handleConfirm(null)}
                          className="rounded-lg bg-green-700 px-3 py-1.5 text-sm font-medium hover:bg-green-600 transition"
                        >
                          Confirm Session
                        </button>
                      )}
                      {(isConfirmed || session.status === "in_progress") && (
                        <button
                          onClick={handleComplete}
                          className="rounded-lg bg-emerald-700 px-3 py-1.5 text-sm font-medium hover:bg-emerald-600 transition"
                          title="Mark this session as completed"
                        >
                          Complete Session
                        </button>
                      )}
                      {(isProposed || session.status === "in_progress") && (
                        <button
                          onClick={handleCancel}
                          className="rounded-lg border border-red-900 px-3 py-1.5 text-sm text-red-400 hover:border-red-700 transition"
                        >
                          Cancel Session
                        </button>
                      )}
                    </div>
                  )}
                </>
              )}
            </section>
          </div>

          {/* ── MIDDLE COLUMN ─────────────────────────────────────────────── */}
          <div className="min-w-0 space-y-6">
            <AudioStatusSection
              session={session}
              isGm={isGm}
              onAction={() => fetchSession(id).then(setSession).catch(() => {})}
            />

            {/* Time slots */}
            <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5">
              <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400 mb-4">
                {isVote ? "Proposed Time Slots" : "Scheduled Time"}
              </h3>

              {session.time_slots.length === 0 ? (
                <p className="text-sm text-gray-500 dark:text-gray-600">No time slots yet.</p>
              ) : (
                <ul className="space-y-2">
                  {session.time_slots.map((slot) => {
                    const isWinner =
                      isScheduled &&
                      session.confirmed_time &&
                      new Date(slot.proposed_time).getTime() ===
                        new Date(session.confirmed_time).getTime();

                    return (
                      <li
                        key={slot.id}
                        className={`flex items-center justify-between rounded-lg px-4 py-3 ${
                          isWinner
                            ? "border border-green-800 bg-green-900/20"
                            : "bg-gray-200/40 dark:bg-gray-800/60"
                        }`}
                      >
                        <span className="text-sm">{fmt(slot.proposed_time)}</span>
                        <div className="flex items-center gap-3">
                          {isWinner && (
                            <span className="text-xs text-green-400 font-medium">Confirmed</span>
                          )}
                          {isGm && isProposed && isVote && (
                            <button
                              onClick={() => handleConfirm(slot.id)}
                              className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                            >
                              Confirm this slot
                            </button>
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}

              {/* Voting grid — vote-mode proposed sessions */}
              {isVote && isProposed && members.length > 0 && (
                <div className="mt-4 border-t border-gray-200 dark:border-gray-800 pt-4">
                  <p className="text-xs text-gray-500 dark:text-gray-500 mb-3">
                    Click your cell to vote &mdash; cycles Yes → Maybe → No → (clear)
                  </p>
                  <VotingGrid
                    session={session}
                    members={members}
                    currentUser={user}
                    initialVotes={votes}
                  />
                </div>
              )}
            </section>

            {/* Session notes */}
            <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5">
              <div className="flex items-center justify-between mb-3">
                <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">Session Notes</h3>
                {isGm && !editingNotes && (
                  <button
                    onClick={() => setEditingNotes(true)}
                    className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                  >
                    {session.session_notes ? "Edit" : "Add notes"}
                  </button>
                )}
              </div>

              {editingNotes ? (
                <form onSubmit={handleSaveNotes} className="space-y-2">
                  <textarea
                    rows={4}
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    placeholder="Post-session notes, recap, highlights…"
                    className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
                  />
                  <div className="flex gap-2 justify-end">
                    <button
                      type="button"
                      onClick={() => setEditingNotes(false)}
                      className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={savingNotes}
                      className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                    >
                      {savingNotes ? "Saving…" : "Save"}
                    </button>
                  </div>
                </form>
              ) : session.session_notes ? (
                <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{session.session_notes}</p>
              ) : (
                <p className="text-sm text-gray-500 dark:text-gray-600">No notes yet.</p>
              )}
            </section>

            {/* Per-user notes — private panel (all users) */}
            {(() => {
              const privateNote = myNotes.find((n) => n.visibility === "private");
              return (
                <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5">
                  <div className="flex items-center justify-between mb-3">
                    <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">My Notes
                      <span className="ml-2 text-xs rounded-full bg-gray-200 dark:bg-gray-800 text-gray-500 dark:text-gray-500 px-2 py-0.5">Private</span>
                    </h3>
                    {!editingPrivate && (
                      <button
                        onClick={() => setEditingPrivate(true)}
                        className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                      >
                        {privateNote ? "Edit" : "Add note"}
                      </button>
                    )}
                  </div>
                  {editingPrivate ? (
                    <form
                      onSubmit={(e) => { e.preventDefault(); handleSaveNote("private", privateInput, setSavingPrivate, setEditingPrivate); }}
                      className="space-y-2"
                    >
                      <textarea
                        rows={4}
                        autoFocus
                        value={privateInput}
                        onChange={(e) => setPrivateInput(e.target.value)}
                        placeholder="Your private notes for this session…"
                        className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
                      />
                      <div className="flex gap-2 justify-end">
                        <button
                          type="button"
                          onClick={() => { setEditingPrivate(false); setPrivateInput(privateNote?.content ?? ""); }}
                          className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition"
                        >
                          Cancel
                        </button>
                        <button
                          type="submit"
                          disabled={savingPrivate}
                          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                        >
                          {savingPrivate ? "Saving…" : "Save"}
                        </button>
                      </div>
                    </form>
                  ) : privateNote?.content ? (
                    <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{privateNote.content}</p>
                  ) : (
                    <p className="text-sm text-gray-500 dark:text-gray-600">No private notes yet.</p>
                  )}
                </section>
              );
            })()}

            {/* Public note panel — GM only */}
            {isGm && (() => {
              const publicNote = myNotes.find((n) => n.visibility === "public");
              return (
                <section className="rounded-xl border border-amber-900/40 bg-gray-50 dark:bg-gray-900 p-5">
                  <div className="flex items-center justify-between mb-3">
                    <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">GM Notes
                      <span className="ml-2 text-xs rounded-full bg-amber-900/50 text-amber-300 px-2 py-0.5">Public — shared with players</span>
                    </h3>
                    {!editingPublic && (
                      <button
                        onClick={() => setEditingPublic(true)}
                        className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                      >
                        {publicNote ? "Edit" : "Add note"}
                      </button>
                    )}
                  </div>
                  {editingPublic ? (
                    <form
                      onSubmit={(e) => { e.preventDefault(); handleSaveNote("public", publicInput, setSavingPublic, setEditingPublic); }}
                      className="space-y-2"
                    >
                      <textarea
                        rows={4}
                        autoFocus
                        value={publicInput}
                        onChange={(e) => setPublicInput(e.target.value)}
                        placeholder="Notes to share with all players in the campaign journal…"
                        className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
                      />
                      <div className="flex gap-2 justify-end">
                        <button
                          type="button"
                          onClick={() => { setEditingPublic(false); setPublicInput(publicNote?.content ?? ""); }}
                          className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition"
                        >
                          Cancel
                        </button>
                        <button
                          type="submit"
                          disabled={savingPublic}
                          className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-medium hover:bg-amber-500 disabled:opacity-50 transition"
                        >
                          {savingPublic ? "Saving…" : "Save"}
                        </button>
                      </div>
                    </form>
                  ) : publicNote?.content ? (
                    <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{publicNote.content}</p>
                  ) : (
                    <p className="text-sm text-gray-500 dark:text-gray-600">No public notes yet.</p>
                  )}
                </section>
              );
            })()}
          </div>

          {/* ── RIGHT RAIL ────────────────────────────────────────────────── */}
          <div className="space-y-6 xl:sticky xl:top-6">
            {/* Attendance — GM only, completed sessions */}
            {isGm && session.status === "completed" && (
              <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5">
                <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400 mb-3">Attendance</h3>
                {attendance.length === 0 ? (
                  <p className="text-sm text-gray-500 dark:text-gray-600">No attendance data.</p>
                ) : (
                  <ul className="space-y-2">
                    {attendance.map((a) => {
                      const member = members.find((m) => m.user_id === a.user_id);
                      return (
                        <li key={a.user_id} className="flex items-center justify-between gap-2">
                          <span className="text-sm truncate">{member?.display_name ?? a.user_id}</span>
                          <button
                            onClick={() => handleToggleAttendance(a.user_id, a.attended)}
                            disabled={attendanceBusy === a.user_id}
                            className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium transition ${
                              a.attended
                                ? "bg-green-900/50 text-green-300 hover:bg-green-900/70"
                                : "bg-gray-800 text-gray-500 hover:bg-gray-700"
                            }`}
                          >
                            {attendanceBusy === a.user_id ? "…" : a.attended ? "Present" : "Absent"}
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </section>
            )}

            {/* Name generator — GM only */}
            <NameGeneratorSection
              session={session}
              isGm={isGm}
              onSessionUpdate={setSession}
            />

            {/* Add to calendar — confirmed sessions */}
            {session.confirmed_time && (
              <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5">
                <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400 mb-3">Add to Calendar</h3>
                <a
                  href={googleCalendarUrl(session)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-2 rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500 hover:text-gray-900 dark:hover:text-white transition"
                >
                  Google Calendar →
                </a>
              </section>
            )}
          </div>

        </div>
      </main>
    </div>
  );
}
