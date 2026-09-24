/**
 * CampaignPlanning — Prep, the GM-only workspace (#379).
 *
 * "Prep" is the only name this surface has to a GM. The route stays
 * `/campaigns/:id/planning` and the component keeps its filename, because
 * bookmarks and Discord embeds point at the URL and renaming the file buys
 * nothing.
 *
 * Phase 1: Name generator with Redis-backed pre-generation.
 * Phase 2: Arc board, beat planner, quests.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";
import { BEATS, HOME, PREP, QUESTS, THE_SHELF, TOOL_LABELS, toolLabel } from "../vocabulary.js";
import GenerationHistory from "../components/GenerationHistory.jsx";
import GeneratorPanel from "../components/GeneratorPanel.jsx";
import BeatNotesEditor from "../components/BeatNotesEditor.jsx";
import BlockedState from "../components/BlockedState.jsx";
import InlineError from "../components/InlineError.jsx";
import { WORKBENCH_TOOL_CONFIGS } from "../components/workbenchTools.jsx";
import { defaultSessionId as defaultShelfSessionId } from "../components/AddToShelf.jsx";
import { fetchCampaign, fetchMembers } from "../api/campaigns.js";
import { fetchSessions, generateNameOptions } from "../api/sessions.js";
// One label for a session in a picker, shared with AddToShelf and the tool
// configs — an untitled session reads as its date, not as "Untitled" (#374).
import { sessionPickerLabel } from "../utils/datetime.js";
import { soonestFirst } from "../utils/sessionOrder.js";
import {
  triggerNamePrefetch, getCachedNameOptions, saveCanonicalName,
  fetchArcs, createArc, updateArc, deleteArc,
  fetchThreads, createThread, updateThread, deleteThread,
} from "../api/planning.js";

// ── Constants ─────────────────────────────────────────────────────────────────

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

const ARC_STATUS_OPTIONS = [
  { value: "planned",   label: "Planned",   color: "text-blue-700 dark:text-blue-400" },
  { value: "active",    label: "Active",    color: "text-green-700 dark:text-green-400" },
  { value: "concluded", label: "Concluded", color: "text-gray-500 dark:text-gray-400" },
];

const QUEST_STATUS_OPTIONS = [
  { value: "rumored",   label: "Rumored",   color: "text-purple-700 dark:text-purple-400" },
  { value: "active",    label: "Active",    color: "text-green-700 dark:text-green-400" },
  { value: "completed", label: "Completed", color: "text-blue-700 dark:text-blue-400" },
  { value: "failed",    label: "Failed",    color: "text-red-700 dark:text-red-400" },
  { value: "abandoned", label: "Abandoned", color: "text-gray-500 dark:text-gray-400" },
];

// Statuses that count as "closed" for the ThreadTracker's open/closed filter,
// counts, and dimmed/line-through styling (the old boolean `resolved` field
// is gone — see #115).
const CLOSED_QUEST_STATUSES = new Set(["completed", "failed", "abandoned"]);

// ── Shared helpers ────────────────────────────────────────────────────────────

function SectionCard({ title, description, children }) {
  return (
    <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
      <div>
        <h2 className="text-sm font-semibold text-gray-900 dark:text-white">{title}</h2>
        {description && (
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">{description}</p>
        )}
      </div>
      {children}
    </div>
  );
}

// ── Arc Board ─────────────────────────────────────────────────────────────────

function ArcBoard({ campaignId }) {
  const [arcs, setArcs] = useState([]);
  const [error, setError] = useState(null);
  const [newTitle, setNewTitle] = useState("");
  const [adding, setAdding] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [editDraft, setEditDraft] = useState({});

  useEffect(() => {
    fetchArcs(campaignId).then(setArcs).catch((e) => setError(e.message));
  }, [campaignId]);

  const handleAdd = async (e) => {
    e.preventDefault();
    if (!newTitle.trim()) return;
    setAdding(true);
    setError(null);
    try {
      const arc = await createArc(campaignId, { title: newTitle.trim() });
      setArcs((prev) => [...prev, arc]);
      setNewTitle("");
    } catch (e) { setError(e.message); }
    finally { setAdding(false); }
  };

  const startEdit = (arc) => {
    setEditingId(arc.id);
    setEditDraft({ title: arc.title, status: arc.status, notes: arc.notes || "" });
  };

  const handleSaveEdit = async (arc) => {
    setError(null);
    try {
      const updated = await updateArc(campaignId, arc.id, editDraft);
      setArcs((prev) => prev.map((a) => (a.id === arc.id ? updated : a)));
      setEditingId(null);
    } catch (e) { setError(e.message); }
  };

  const handleDelete = async (arcId) => {
    if (!confirm("Delete this arc?")) return;
    setError(null);
    try {
      await deleteArc(campaignId, arcId);
      setArcs((prev) => prev.filter((a) => a.id !== arcId));
    } catch (e) { setError(e.message); }
  };

  const handleMoveUp = async (arc, idx) => {
    if (idx === 0) return;
    const prev = arcs[idx - 1];
    setError(null);
    try {
      const [updatedArc, updatedPrev] = await Promise.all([
        updateArc(campaignId, arc.id, { sort_order: prev.sort_order }),
        updateArc(campaignId, prev.id, { sort_order: arc.sort_order }),
      ]);
      setArcs((list) => list.map((a) => {
        if (a.id === arc.id) return updatedArc;
        if (a.id === prev.id) return updatedPrev;
        return a;
      }).sort((a, b) => a.sort_order - b.sort_order));
    } catch (e) { setError(e.message); }
  };

  return (
    <SectionCard
      title="Story Arcs"
      description="Named arcs in campaign order. Drag to reorder using the ↑ buttons."
    >
      <InlineError message={error} boxed />

      {arcs.length === 0 && (
        <p className="text-xs text-gray-500 dark:text-gray-600">No arcs yet — add one below.</p>
      )}

      <div className="space-y-2">
        {arcs.map((arc, idx) => {
          const statusOpt = ARC_STATUS_OPTIONS.find((o) => o.value === arc.status) ?? ARC_STATUS_OPTIONS[0];
          const isEditing = editingId === arc.id;
          return (
            <div key={arc.id} className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-3 space-y-2">
              {isEditing ? (
                <div className="space-y-2">
                  <input
                    className="w-full rounded bg-gray-100 dark:bg-gray-900 px-2 py-1.5 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-indigo-500"
                    value={editDraft.title}
                    onChange={(e) => setEditDraft((d) => ({ ...d, title: e.target.value }))}
                  />
                  <select
                    value={editDraft.status}
                    onChange={(e) => setEditDraft((d) => ({ ...d, status: e.target.value }))}
                    className="rounded bg-gray-100 dark:bg-gray-900 px-2 py-1 text-xs text-gray-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-indigo-500"
                  >
                    {ARC_STATUS_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                  </select>
                  <textarea
                    rows={2}
                    placeholder="Notes (optional)"
                    value={editDraft.notes}
                    onChange={(e) => setEditDraft((d) => ({ ...d, notes: e.target.value }))}
                    className="w-full rounded bg-gray-100 dark:bg-gray-900 px-2 py-1.5 text-xs text-gray-700 dark:text-gray-300 focus:outline-none focus:ring-1 focus:ring-indigo-500 resize-none"
                  />
                  <div className="flex gap-2">
                    <button onClick={() => handleSaveEdit(arc)} className="rounded bg-indigo-600 px-2.5 py-1 text-xs font-medium hover:bg-indigo-500 transition">Save</button>
                    <button onClick={() => setEditingId(null)} className="rounded px-2.5 py-1 text-xs text-gray-500 hover:text-gray-300 transition">Cancel</button>
                  </div>
                </div>
              ) : (
                <div className="flex items-start gap-2">
                  <div className="flex flex-col gap-1 mr-1">
                    <button onClick={() => handleMoveUp(arc, idx)} disabled={idx === 0} className="text-gray-400 hover:text-white disabled:opacity-20 text-xs leading-none">↑</button>
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-medium text-gray-900 dark:text-white truncate">{arc.title}</span>
                      <span className={`text-xs ${statusOpt.color}`}>{statusOpt.label}</span>
                    </div>
                    {arc.notes && <p className="mt-1 text-xs text-gray-500 dark:text-gray-400 whitespace-pre-wrap">{arc.notes}</p>}
                  </div>
                  <div className="flex gap-2 shrink-0">
                    <button onClick={() => startEdit(arc)} className="text-xs text-indigo-400 hover:text-indigo-300 transition">Edit</button>
                    <button onClick={() => handleDelete(arc.id)} className="text-xs text-red-500 hover:text-red-400 transition">Delete</button>
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>

      <form onSubmit={handleAdd} className="flex gap-2">
        <input
          value={newTitle}
          onChange={(e) => setNewTitle(e.target.value)}
          placeholder="New arc title…"
          className="flex-1 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-indigo-500"
        />
        <button type="submit" disabled={adding || !newTitle.trim()} className="rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition">
          {adding ? "Adding…" : "Add Arc"}
        </button>
      </form>
    </SectionCard>
  );
}

// ── Beat Planner ─────────────────────────────────────────────────────────────

function BeatPlanner({ campaignId, sessions, campaignTimeZone, refreshToken = 0 }) {
  // Empty until the GM moves the picker; until then the selection follows the
  // default below (#182). Which session is selected is a question about the
  // sessions in hand, not a value an effect has to go and set once they land.
  const [pickedId, setPickedId] = useState("");
  // Reported up by the editor so this component can guard its own dropdown
  // (#410) without owning the draft.
  const [dirty, setDirty] = useState(false);

  // Soonest-first, and defaulted to the session a GM is about to run rather
  // than the furthest-out occurrence the API happens to list first (#302).
  const activeSessions = soonestFirst(
    sessions.filter((s) => ["proposed", "confirmed", "in_progress"].includes(s.status))
  );
  const defaultSessionId =
    activeSessions.length > 0
      ? defaultShelfSessionId(activeSessions) || activeSessions[0].id
      : "";
  const selectedId = pickedId || defaultSessionId;

  const handleSessionChange = (id) => {
    // #410 — this used to overwrite the draft unconditionally. Switching
    // session in the planner's *own* dropdown silently discarded whatever the
    // GM was mid-typing; not an external navigation they might expect to cost
    // them something, but the tool's own control.
    if (
      dirty &&
      !confirm(
        "You have unsaved prep notes for the current session. " +
          "Switching sessions will discard them. Continue?"
      )
    ) {
      return;
    }
    setPickedId(id);
  };

  return (
    <SectionCard
      title={BEATS}
      description="GM-only notes for an upcoming session — intended outcome, planned encounters, hooks to introduce."
    >
      {activeSessions.length === 0 ? (
        <p className="text-xs text-gray-500 dark:text-gray-600">No upcoming sessions.</p>
      ) : (
        <div className="space-y-3">
          <select
            value={selectedId}
            onChange={(e) => handleSessionChange(e.target.value)}
            aria-label="Session"
            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {activeSessions.map((s) => (
              <option key={s.id} value={s.id}>
                {sessionPickerLabel(s, campaignTimeZone)}
                {" "}({s.status})
              </option>
            ))}
          </select>
          {/* The editor owns load/dirty/save; keying it by session means a
              switch starts from a clean load rather than the previous
              session's draft. */}
          {selectedId && (
            <BeatNotesEditor
              key={selectedId}
              campaignId={campaignId}
              sessionId={selectedId}
              refreshToken={refreshToken}
              onDirtyChange={setDirty}
            />
          )}
        </div>
      )}
    </SectionCard>
  );
}

// ── Quests (the GM side of plot threads) ─────────────────────────────────────

function ThreadTracker({ campaignId, sessions, campaignTimeZone }) {
  const [threads, setThreads] = useState([]);
  const [error, setError] = useState(null);
  const [showClosed, setShowClosed] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newIntroSession, setNewIntroSession] = useState("");
  const [newStatus, setNewStatus] = useState("active");
  const [newPlayerVisible, setNewPlayerVisible] = useState(false);
  const [newPlayerSummary, setNewPlayerSummary] = useState("");
  const [adding, setAdding] = useState(false);
  const [expandedId, setExpandedId] = useState(null);
  const [editDraft, setEditDraft] = useState({});

  useEffect(() => {
    fetchThreads(campaignId).then(setThreads).catch((e) => setError(e.message));
  }, [campaignId]);

  const handleAdd = async (e) => {
    e.preventDefault();
    if (!newTitle.trim()) return;
    setAdding(true);
    setError(null);
    try {
      const thread = await createThread(campaignId, {
        title: newTitle.trim(),
        introduced_session_id: newIntroSession || null,
        status: newStatus,
        player_visible: newPlayerVisible,
        player_summary: newPlayerSummary.trim() || null,
      });
      setThreads((prev) => [thread, ...prev]);
      setNewTitle("");
      setNewIntroSession("");
      setNewStatus("active");
      setNewPlayerVisible(false);
      setNewPlayerSummary("");
    } catch (e) { setError(e.message); }
    finally { setAdding(false); }
  };

  const handleToggleVisible = async (thread) => {
    setError(null);
    try {
      const updated = await updateThread(campaignId, thread.id, { player_visible: !thread.player_visible });
      setThreads((prev) => prev.map((t) => (t.id === thread.id ? updated : t)));
    } catch (e) { setError(e.message); }
  };

  const handleSaveEdit = async (thread) => {
    setError(null);
    try {
      const updated = await updateThread(campaignId, thread.id, editDraft);
      setThreads((prev) => prev.map((t) => (t.id === thread.id ? updated : t)));
      setExpandedId(null);
    } catch (e) { setError(e.message); }
  };

  const handleDelete = async (threadId) => {
    if (!confirm("Delete this thread?")) return;
    setError(null);
    try {
      await deleteThread(campaignId, threadId);
      setThreads((prev) => prev.filter((t) => t.id !== threadId));
    } catch (e) { setError(e.message); }
  };

  const isClosed = (thread) => CLOSED_QUEST_STATUSES.has(thread.status);
  const visible = showClosed ? threads : threads.filter((t) => !isClosed(t));
  const sessionLabel = (id) => {
    const s = sessions.find((s) => s.id === id);
    if (!s) return id?.slice(0, 8);
    return sessionPickerLabel(s, campaignTimeZone);
  };

  return (
    <SectionCard
      title="Quests"
      description="Open story hooks, outstanding player goals, and unresolved narrative threads."
    >
      <InlineError message={error} boxed />

      <div className="flex items-center justify-between">
        <span className="text-xs text-gray-500 dark:text-gray-500">
          {threads.filter((t) => !isClosed(t)).length} open · {threads.filter((t) => isClosed(t)).length} closed
        </span>
        <button
          onClick={() => setShowClosed((v) => !v)}
          className="text-xs text-indigo-400 hover:text-indigo-300 transition"
        >
          {showClosed ? "Hide closed" : "Show closed"}
        </button>
      </div>

      {visible.length === 0 && (
        <p className="text-xs text-gray-500 dark:text-gray-600">
          {showClosed ? "No threads yet." : "No open threads."}
        </p>
      )}

      <div className="space-y-2">
        {visible.map((thread) => {
          const isExpanded = expandedId === thread.id;
          const closed = isClosed(thread);
          const statusOpt = QUEST_STATUS_OPTIONS.find((o) => o.value === thread.status) ?? QUEST_STATUS_OPTIONS[0];
          return (
            <div
              key={thread.id}
              className={`rounded-lg border px-3 py-2.5 space-y-2 ${
                closed
                  ? "border-gray-200 dark:border-gray-800 opacity-60"
                  : "border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60"
              }`}
            >
              <div className="flex items-start gap-2">
                <label
                  className="mt-0.5 flex flex-col items-center gap-0.5 shrink-0"
                  title={thread.player_visible ? "Visible to players — click to hide" : "Hidden from players — click to show"}
                >
                  <input
                    type="checkbox"
                    checked={thread.player_visible}
                    onChange={() => handleToggleVisible(thread)}
                    className="accent-indigo-500"
                  />
                  <span className="text-[10px] leading-none text-gray-500 dark:text-gray-500">Players</span>
                </label>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <p className={`text-sm font-medium ${closed ? "line-through text-gray-500" : "text-gray-900 dark:text-white"}`}>
                      {thread.title}
                    </p>
                    <span className={`text-xs ${statusOpt.color}`}>{statusOpt.label}</span>
                  </div>
                  {thread.introduced_session_id && (
                    <p className="text-xs text-gray-500 dark:text-gray-500">
                      Introduced: {sessionLabel(thread.introduced_session_id)}
                    </p>
                  )}
                  {thread.player_summary && !isExpanded && (
                    <p className="text-xs text-emerald-400 mt-0.5 line-clamp-2">Player summary: {thread.player_summary}</p>
                  )}
                  {thread.notes && !isExpanded && (
                    <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5 line-clamp-2">{thread.notes}</p>
                  )}
                </div>
                <div className="flex gap-2 shrink-0">
                  <button
                    onClick={() => {
                      if (isExpanded) { setExpandedId(null); return; }
                      setExpandedId(thread.id);
                      setEditDraft({
                        title: thread.title,
                        notes: thread.notes || "",
                        introduced_session_id: thread.introduced_session_id,
                        status: thread.status,
                        player_summary: thread.player_summary || "",
                      });
                    }}
                    className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                  >
                    {isExpanded ? "Cancel" : "Edit"}
                  </button>
                  <button onClick={() => handleDelete(thread.id)} className="text-xs text-red-500 hover:text-red-400 transition">Delete</button>
                </div>
              </div>

              {isExpanded && (
                <div className="space-y-2 pt-1 border-t border-gray-200 dark:border-gray-700">
                  <input
                    className="w-full rounded bg-gray-100 dark:bg-gray-900 px-2 py-1.5 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-indigo-500"
                    value={editDraft.title}
                    onChange={(e) => setEditDraft((d) => ({ ...d, title: e.target.value }))}
                    placeholder="Thread title"
                  />
                  <select
                    value={editDraft.status}
                    onChange={(e) => setEditDraft((d) => ({ ...d, status: e.target.value }))}
                    className="rounded bg-gray-100 dark:bg-gray-900 px-2 py-1 text-xs text-gray-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-indigo-500"
                  >
                    {QUEST_STATUS_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                  </select>
                  <div>
                    <p className="text-[10px] uppercase tracking-wide text-gray-500 dark:text-gray-500">GM notes (private)</p>
                    <textarea
                      rows={3}
                      value={editDraft.notes}
                      onChange={(e) => setEditDraft((d) => ({ ...d, notes: e.target.value }))}
                      placeholder="Notes only the GM can see…"
                      className="w-full rounded bg-gray-100 dark:bg-gray-900 px-2 py-1.5 text-xs text-gray-700 dark:text-gray-300 focus:outline-none focus:ring-1 focus:ring-indigo-500 resize-none"
                    />
                  </div>
                  <div>
                    <p className="text-[10px] uppercase tracking-wide text-gray-500 dark:text-gray-500">Player summary (shown in the quest log)</p>
                    <textarea
                      rows={2}
                      value={editDraft.player_summary}
                      onChange={(e) => setEditDraft((d) => ({ ...d, player_summary: e.target.value }))}
                      placeholder="What players see when this thread is visible to them…"
                      className="w-full rounded bg-gray-100 dark:bg-gray-900 px-2 py-1.5 text-xs text-gray-700 dark:text-gray-300 focus:outline-none focus:ring-1 focus:ring-indigo-500 resize-none"
                    />
                  </div>
                  <select
                    value={editDraft.introduced_session_id || ""}
                    onChange={(e) => setEditDraft((d) => ({ ...d, introduced_session_id: e.target.value || null }))}
                    className="w-full rounded bg-gray-100 dark:bg-gray-900 px-2 py-1 text-xs text-gray-900 dark:text-white focus:outline-none focus:ring-1 focus:ring-indigo-500"
                  >
                    <option value="">No session linked</option>
                    {sessions.map((s) => (
                      <option key={s.id} value={s.id}>
                        {sessionPickerLabel(s, campaignTimeZone)}
                      </option>
                    ))}
                  </select>
                  <button onClick={() => handleSaveEdit(thread)} className="rounded bg-indigo-600 px-2.5 py-1 text-xs font-medium hover:bg-indigo-500 transition">Save</button>
                </div>
              )}
            </div>
          );
        })}
      </div>

      <form onSubmit={handleAdd} className="space-y-2 pt-2 border-t border-gray-200 dark:border-gray-800">
        <div className="flex gap-2">
          <input
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            placeholder="New thread title…"
            className="flex-1 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
          <select
            value={newStatus}
            onChange={(e) => setNewStatus(e.target.value)}
            className="rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-2 text-xs text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {QUEST_STATUS_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
          <button type="submit" disabled={adding || !newTitle.trim()} className="rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition">
            {adding ? "Adding…" : "Add"}
          </button>
        </div>
        <select
          value={newIntroSession}
          onChange={(e) => setNewIntroSession(e.target.value)}
          className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-xs text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
        >
          <option value="">Introduced in session (optional)…</option>
          {sessions.map((s) => (
            <option key={s.id} value={s.id}>
              {sessionPickerLabel(s, campaignTimeZone)}
            </option>
          ))}
        </select>
        <textarea
          rows={2}
          value={newPlayerSummary}
          onChange={(e) => setNewPlayerSummary(e.target.value)}
          placeholder="Player summary (optional) — shown in the quest log if visible to players"
          className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-xs placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
        />
        <label className="flex items-center gap-2 text-xs text-gray-500 dark:text-gray-500">
          <input
            type="checkbox"
            checked={newPlayerVisible}
            onChange={(e) => setNewPlayerVisible(e.target.checked)}
            className="accent-indigo-500"
          />
          Visible to players (GM notes stay private either way — only the player summary is shown)
        </label>
      </form>
    </SectionCard>
  );
}

// ── Name Generator ────────────────────────────────────────────────────────────

function NameGeneratorPanel({ campaignId, sessions, campaignTimeZone }) {
  const [category, setCategory] = useState("npc");
  const [customPrompt, setCustomPrompt] = useState("");
  const [options, setOptions] = useState([]);
  const [activeCategory, setActiveCategory] = useState(null);
  const [editingDesc, setEditingDesc] = useState({});
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [message, setMessage] = useState(null);
  const [isCached, setIsCached] = useState(false);
  // As in the Beat Planner: empty until the GM picks, defaulted below (#182).
  const [pickedSessionId, setPickedSessionId] = useState("");

  // Same picker rule as everywhere else (#302). Memoised because the default
  // it produces is a dependency of the handlers below, and a value read out of
  // a fresh array each render is one the compiler cannot treat as settled.
  const activeSessions = useMemo(
    () => soonestFirst(
      sessions.filter((s) => ["proposed", "confirmed", "in_progress"].includes(s.status))
    ),
    [sessions],
  );
  const defaultSessionId = useMemo(
    () =>
      activeSessions.length > 0
        ? defaultShelfSessionId(activeSessions) || activeSessions[0].id
        : "",
    [activeSessions],
  );
  const selectedSessionId = pickedSessionId || defaultSessionId;

  const handleLoad = useCallback(async () => {
    setBusy("load");
    setError(null);
    setMessage(null);
    setEditingDesc({});
    try {
      const result = await getCachedNameOptions(campaignId, category);
      setOptions(result.options ?? []);
      setActiveCategory(category);
      setIsCached(result.cached ?? false);
    } catch (err) { setError(err.message); }
    finally { setBusy(null); }
  }, [campaignId, category]);

  const handleGenerateCustom = useCallback(async () => {
    if (!customPrompt.trim()) { handleLoad(); return; }
    if (!selectedSessionId) {
      setError("Select a session above to use a custom prompt, or clear the prompt for random suggestions.");
      return;
    }
    setBusy("load");
    setError(null);
    setMessage(null);
    setEditingDesc({});
    try {
      const result = await generateNameOptions(selectedSessionId, { category, prompt: customPrompt.trim(), count: 6 });
      setOptions(result.options ?? []);
      setActiveCategory(category);
      setIsCached(false);
    } catch (err) { setError(err.message); }
    finally { setBusy(null); }
  }, [category, customPrompt, selectedSessionId, handleLoad]);

  const handleRerollDescription = useCallback(async (opt) => {
    if (!selectedSessionId) { setError("Select a session to re-roll descriptions."); return; }
    const key = `reroll:${opt.name}`;
    setBusy(key); setError(null);
    try {
      const result = await generateNameOptions(selectedSessionId, {
        category: activeCategory,
        prompt: `Generate a description for: ${opt.name}.`,
        count: 1,
      });
      const refreshed = result.options?.[0];
      if (refreshed) {
        setOptions((prev) => prev.map((o) => o.name === opt.name ? { ...o, description: refreshed.description } : o));
        setEditingDesc((prev) => { const next = { ...prev }; delete next[opt.name]; return next; });
      }
    } catch (err) { setError(err.message); }
    finally { setBusy(null); }
  }, [activeCategory, selectedSessionId]);

  const handleSelect = useCallback(async (opt) => {
    if (!selectedSessionId) { setError("Select a session to save a name to the campaign wiki."); return; }
    const key = `select:${opt.name}`;
    setBusy(key); setError(null); setMessage(null);
    const description = editingDesc[opt.name] ?? opt.description ?? "";
    try {
      await saveCanonicalName(selectedSessionId, {
        category: activeCategory,
        prompt: customPrompt.trim() || null,
        selected_name: opt.name,
        selected_description: description,
        options: options.map((o) => ({ name: o.name, description: editingDesc[o.name] ?? o.description ?? "" })),
      });
      setMessage(`Saved "${opt.name}" and added it to the campaign lore.`);
    } catch (err) { setError(err.message); }
    finally { setBusy(null); }
  }, [activeCategory, customPrompt, editingDesc, options, selectedSessionId]);

  return (
    <SectionCard
      title="Name Generator"
      description="Options are pre-generated in the background for instant results. Leave the prompt blank to use cached suggestions, or enter a prompt for custom options."
    >
      {/* Session selector */}
      <div className="space-y-1">
        <p className="text-xs text-gray-500 dark:text-gray-500">Session context (for saving names to the wiki)</p>
        {activeSessions.length > 0 ? (
          <select
            value={selectedSessionId}
            onChange={(e) => setPickedSessionId(e.target.value)}
            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {activeSessions.map((s) => (
              <option key={s.id} value={s.id}>
                {sessionPickerLabel(s, campaignTimeZone)}
              </option>
            ))}
          </select>
        ) : (
          <p className="text-xs text-gray-500 dark:text-gray-600">No active sessions — create one to save names to the wiki.</p>
        )}
      </div>

      <InlineError message={error} boxed />
      {message && (
        <p className="rounded-lg bg-emerald-900/30 border border-emerald-800 px-3 py-2 text-xs text-emerald-300">{message}</p>
      )}

      <div className="space-y-3">
        <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
          Category
          <select
            value={category}
            onChange={(e) => { setCategory(e.target.value); setOptions([]); setError(null); setMessage(null); }}
            className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {NAME_CATEGORY_OPTIONS.map((opt) => <option key={opt.value} value={opt.value}>{opt.label}</option>)}
          </select>
        </label>

        <textarea
          rows={2}
          value={customPrompt}
          onChange={(e) => setCustomPrompt(e.target.value)}
          placeholder="Optional — describe what needs a name. Leave blank for pre-generated random suggestions."
          className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
        />

        <div className="flex items-center justify-between">
          {isCached && options.length > 0 && (
            <span className="text-xs text-gray-500 dark:text-gray-600">Served from cache</span>
          )}
          <button
            type="button"
            onClick={customPrompt.trim() ? handleGenerateCustom : handleLoad}
            disabled={busy === "load"}
            className="ml-auto rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
          >
            {busy === "load" ? "Loading…" : customPrompt.trim() ? "Generate Options" : "Load Suggestions"}
          </button>
        </div>
      </div>

      {options.length > 0 && (
        <div className="space-y-3">
          <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide">Suggestions</p>
          <div className="space-y-3">
            {options.map((opt) => {
              const descValue = editingDesc[opt.name] ?? opt.description ?? "";
              const isRerolling = busy === `reroll:${opt.name}`;
              const isSelecting = busy === `select:${opt.name}`;
              return (
                <div key={opt.name} className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800/60 p-3 space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-sm font-medium text-gray-900 dark:text-white">{opt.name}</span>
                    <button
                      type="button"
                      onClick={() => handleSelect(opt)}
                      disabled={Boolean(busy) || !selectedSessionId}
                      className="shrink-0 rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                    >
                      {isSelecting ? "Saving…" : "Use this name"}
                    </button>
                  </div>
                  <textarea
                    rows={2}
                    value={descValue}
                    onChange={(e) => setEditingDesc((prev) => ({ ...prev, [opt.name]: e.target.value }))}
                    className="w-full rounded bg-gray-100 dark:bg-gray-900 px-2 py-1.5 text-xs text-gray-700 dark:text-gray-300 focus:outline-none focus:ring-1 focus:ring-indigo-500 resize-none"
                  />
                  <div className="flex justify-end">
                    <button
                      type="button"
                      onClick={() => handleRerollDescription(opt)}
                      disabled={Boolean(busy) || !selectedSessionId}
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
    </SectionCard>
  );
}

// ── Prep tool registry ───────────────────────────────────────────────────────

// tool_ids GenerationHistory rows can carry that map onto a palette tool —
// used by handleReopen below to switch the active tool on "Re-open".
const WORKBENCH_REOPEN_TOOL_IDS = new Set([
  "names", "description", "rumor", "random_table", "loot_parcel",
  "session_prep", "instant_npc", "npc_voice", "series_titles", "arc_suggester",
]);

/**
 * The palette: six top-level entries, thirteen tools (#374).
 *
 * A flat list of thirteen sibling generators asked the GM to choose between
 * "Rumor Mill", "Random Table" and "Series Titles" as if those were comparable
 * decisions, and buried the one tool most of them came for. Each entry here is
 * a *job* — prep the next session, run the arcs, keep the quests — and the
 * tools that serve it sit behind sub-tabs inside it. Nothing was dropped:
 *
 *   Session Prep  session_prep + the Beat Planner for the same session's
 *                 notes, and Series Titles, which titles the very session you
 *                 are prepping.
 *   Story Arcs    the Arc Board and the suggester that fills it.
 *   Quests        the tracker and the Rumor Mill, whose only action is
 *                 "add as a plot thread".
 *   NPCs          conjure one, then get voice cues for one.
 *   Names         on its own — it is a different question from "invent an NPC".
 *   At the Table  the three improv aids you reach for mid-session.
 *
 * `activeToolId` stays a *leaf* id throughout, so `?tool=`, `handleReopen`'s
 * `tool_id` matching and Generation History's labels are all unaffected.
 */
const PALETTE = [
  { id: "prep", label: PREP, tools: ["session_prep", "beats", "series_titles"] },
  { id: "arcs", label: "Story Arcs", tools: ["arcs", "arc_suggester"] },
  { id: "quests", label: QUESTS, tools: ["threads", "rumor"] },
  { id: "npcs", label: "NPCs", tools: ["instant_npc", "npc_voice"] },
  { id: "names", label: TOOL_LABELS.names, tools: ["names"] },
  { id: "table", label: "At the Table", tools: ["description", "random_table", "loot_parcel"] },
];

const ALL_TOOL_IDS = new Set(PALETTE.flatMap((g) => g.tools));

// Session Prep, not the Beat Planner (#374). Prep exists to answer "what am I
// running on Tuesday"; opening on an empty notes box put the GM one more click
// from the thing they came for.
const DEFAULT_TOOL_ID = "session_prep";

// ── Page shell ────────────────────────────────────────────────────────────────

export default function CampaignPlanning() {
  const { id: campaignId } = useParams();
  const { user } = useAuth();
  // Prep is the GM's workspace, and a non-GM used to be bounced back to the
  // campaign page with no message at all — which reads as a broken link, not
  // as a restriction, and this is a page you reach by *following a link a GM
  // shared* (#382). The nav bar already hides Prep from players, so nobody
  // arrives here by wandering.
  const [blocked, setBlocked] = useState(false);

  const [campaign, setCampaign] = useState(null);
  const [sessions, setSessions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [prefetchStatus, setPrefetchStatus] = useState("idle");
  // The reason the prefetch failed. "error" was being stored and never
  // rendered, so a GM whose name suggestions were not being warmed — usually
  // because the LLM endpoint is unset or unreachable — saw an ordinary page
  // and a slow Name Generator (#377).
  const [prefetchError, setPrefetchError] = useState(null);
  // Default to the primary planning organizer so the page opens on familiar
  // ground; the palette reaches every generator from there.
  // `?tool=` and `?session=` are how "Prep this session" arrives from a session
  // or campaign page (#374). Read once into state: the link is the entry point,
  // not a live binding, and the URL stays as it was so it can be bookmarked or
  // shared.
  const [searchParams] = useSearchParams();
  const [activeToolId, setActiveToolId] = useState(() => {
    const asked = searchParams.get("tool");
    return asked && ALL_TOOL_IDS.has(asked) ? asked : DEFAULT_TOOL_ID;
  });
  const [requestedSessionId] = useState(() => searchParams.get("session") || null);
  // Bumped when a tool writes a session's prep notes (#303), so an editor
  // showing those notes re-reads instead of sitting on a copy that is now a
  // revision behind.
  const [prepNotesVersion, setPrepNotesVersion] = useState(0);
  // Bumped when a run starts or finishes, so Generation History refetches (#374).
  const [historyVersion, setHistoryVersion] = useState(0);
  // The history row a "Re-open" is currently showing, if any (#304).
  const [reopenRun, setReopenRun] = useState(null);
  const prefetchFiredRef = useRef(false);

  const handleWrote = useCallback(() => setPrepNotesVersion((v) => v + 1), []);
  const handleRunComplete = useCallback(() => setHistoryVersion((v) => v + 1), []);

  useEffect(() => {
    Promise.all([fetchCampaign(campaignId), fetchMembers(campaignId), fetchSessions(campaignId)])
      .then(([c, members, sessionList]) => {
        const isGm = members.some((m) => m.user_id === user?.id && m.role === "gm");
        if (!isGm) { setBlocked(true); return; }
        setCampaign(c);
        setSessions(sessionList || []);

        if (!prefetchFiredRef.current) {
          prefetchFiredRef.current = true;
          triggerNamePrefetch(campaignId)
            .then(() => setPrefetchStatus("queued"))
            // The commonest failure here is a 503: no LLM endpoint is
            // configured, in which case nothing on this page that generates
            // will work either, and saying so once at the top beats thirteen
            // tools each failing on their own (#377).
            .catch((e) => {
              setPrefetchStatus("error");
              setPrefetchError(e.message);
            });
        }
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [campaignId, user?.id]);

  // "Re-open" from Generation History switches to the run's tool *and* hands
  // the run itself to the panel, which seeds its inputs and its result sheet
  // from it (#304). Switching the tool alone was the bug: the row said
  // "Re-open" and delivered an empty panel, with the output it had just
  // promised sitting in the row it came from.
  const handleReopen = useCallback((result) => {
    if (!result?.tool_id || !WORKBENCH_REOPEN_TOOL_IDS.has(result.tool_id)) return;
    setActiveToolId(result.tool_id);
    setReopenRun(result.status === "ready" && result.output ? result : null);
  }, []);

  // Any change the GM makes in a panel is theirs, not the reopened run's, so
  // the run stops being the panel's seed as soon as they leave it.
  const selectTool = useCallback((toolId) => {
    setActiveToolId(toolId);
    setReopenRun(null);
  }, []);

  if (loading) {
    return (
      <div className="min-h-screen bg-white dark:bg-gray-950 text-gray-900 dark:text-white flex items-center justify-center">
        <p className="text-gray-500">Loading…</p>
      </div>
    );
  }

  if (blocked) {
    return (
      <BlockedState
        message="Prep is for the GM of this campaign."
        detail="It is where the GM plans a session — the notes and generated material behind the screen. Everything meant for the party is on the campaign and session pages."
        links={[
          { to: `/campaigns/${campaignId}`, label: "Back to the campaign" },
          { to: "/dashboard", label: HOME },
        ]}
      />
    );
  }

  if (error) {
    return (
      <div className="min-h-screen bg-white dark:bg-gray-950 text-gray-900 dark:text-white flex items-center justify-center">
        <p className="text-red-400">{error}</p>
      </div>
    );
  }

  const campaignTimeZone = campaign?.timezone;

  // Every generative tool is one config-driven GeneratorPanel (#234). The key
  // carries the reopened run's id as well as the tool id, so re-opening a
  // second run of the same tool remounts the panel and re-seeds it (#304)
  // instead of leaving the first run's sheet on screen.
  const run = reopenRun?.tool_id === activeToolId ? reopenRun : null;
  const genPanel = (id) => (
    <GeneratorPanel
      key={`${id}:${run?.id ?? "new"}`}
      config={WORKBENCH_TOOL_CONFIGS[id]}
      campaignId={campaignId}
      sessions={sessions}
      timeZone={campaignTimeZone}
      preselectSessionId={requestedSessionId}
      onWrote={handleWrote}
      onRunComplete={handleRunComplete}
      initialRun={run}
    />
  );

  // The four tools that are bespoke components rather than GeneratorPanel
  // configs. Everything else in PALETTE resolves to genPanel().
  const renderTool = {
    arcs: () => <ArcBoard campaignId={campaignId} />,
    beats: () => (
      <BeatPlanner
        campaignId={campaignId}
        sessions={sessions}
        campaignTimeZone={campaignTimeZone}
        refreshToken={prepNotesVersion}
      />
    ),
    threads: () => (
      <ThreadTracker
        campaignId={campaignId}
        sessions={sessions}
        campaignTimeZone={campaignTimeZone}
      />
    ),
    names: () => (
      <NameGeneratorPanel
        campaignId={campaignId}
        sessions={sessions}
        campaignTimeZone={campaignTimeZone}
      />
    ),
  };
  const renderLeaf = (id) => (renderTool[id] ?? (() => genPanel(id)))();

  const activeGroup =
    PALETTE.find((g) => g.tools.includes(activeToolId)) ?? PALETTE[0];
  const leaves = activeGroup.tools.map((id) => ({ id, label: toolLabel(id) }));

  // Same "which session" rule as AddToShelf: prefer in-progress, else the
  // earliest upcoming session; hidden entirely if there's nowhere to send it.
  const shelfTargetId = defaultShelfSessionId(sessions);

  return (
    <div className="bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4 flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <Link
            to={`/campaigns/${campaignId}`}
            className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition text-sm truncate"
          >
            ← {campaign?.name ?? "Campaign"}
          </Link>
          <span className="text-gray-400 dark:text-gray-700 shrink-0">/</span>
          <h1 className="text-sm font-semibold text-gray-900 dark:text-white shrink-0">{PREP}</h1>
          {prefetchStatus === "queued" && (
            <span className="hidden lg:inline text-xs text-gray-400 dark:text-gray-600 shrink-0 whitespace-nowrap">
              Pre-generating name suggestions…
            </span>
          )}
        </div>
        <div className="flex items-center gap-3">
          {shelfTargetId && (
            <Link
              to={`/sessions/${shelfTargetId}/shelf`}
              className="hidden sm:flex items-center gap-1.5 rounded border border-gray-300 dark:border-gray-700 px-2 py-1 text-xs text-gray-500 hover:text-gray-900 dark:hover:text-white transition"
            >
              {THE_SHELF}
            </Link>
          )}
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-4 py-8 grid grid-cols-1 gap-8 md:grid-cols-[210px_minmax(0,1fr)] md:gap-6 lg:grid-cols-[210px_minmax(0,1fr)_320px] lg:gap-6">
        {/* Left rail: tool palette (md and up — mobile uses the <select> below). */}
        <nav aria-label="Prep tools" className="hidden md:block">
          <ul className="space-y-0.5">
            {PALETTE.map((group) => {
              const active = group.tools.includes(activeToolId);
              return (
                <li key={group.id}>
                  <button
                    type="button"
                    onClick={() => selectTool(group.tools[0])}
                    aria-current={active ? "true" : undefined}
                    className={`w-full rounded-lg px-2.5 py-1.5 text-left text-sm transition ${
                      active
                        ? "bg-indigo-600 text-white"
                        : "text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-white"
                    }`}
                  >
                    {group.label}
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>

        {/* Center: active tool's panel. Below md, a <select> stands in for the palette. */}
        <div className="min-w-0 space-y-6">
          <select
            aria-label="Prep tool"
            value={activeToolId}
            onChange={(e) => selectTool(e.target.value)}
            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500 md:hidden"
          >
            {PALETTE.map((group) => (
              <optgroup key={group.id} label={group.label}>
                {group.tools.map((id) => (
                  <option key={id} value={id}>{toolLabel(id)}</option>
                ))}
              </optgroup>
            ))}
          </select>

          {/* Sub-tabs, only where a top-level entry has more than one tool
              under it. This is the whole of the fold: nothing was removed, the
              rail just stopped being a flat list of thirteen. */}
          {leaves.length > 1 && (
            <div
              role="tablist"
              aria-label={`${activeGroup.label} tools`}
              className="hidden md:flex flex-wrap gap-1 border-b border-gray-200 dark:border-gray-800 pb-2"
            >
              {leaves.map((leaf) => (
                <button
                  key={leaf.id}
                  type="button"
                  role="tab"
                  aria-selected={activeToolId === leaf.id}
                  onClick={() => selectTool(leaf.id)}
                  className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                    activeToolId === leaf.id
                      ? "bg-gray-200 dark:bg-gray-800 text-gray-900 dark:text-white"
                      : "text-gray-500 hover:text-gray-900 dark:hover:text-white"
                  }`}
                >
                  {leaf.label}
                </button>
              ))}
            </div>
          )}

          {prefetchStatus === "error" && (
            <InlineError
              message={`Couldn't pre-generate name suggestions — the tools here still work, but anything that asks the model will be slower the first time. ${prefetchError}`}
            />
          )}

          {renderLeaf(activeToolId)}
        </div>

        {/* Right rail: persistent generation history/scratchpad (#138). Full
            width below the palette+center row at md, its own column at lg. */}
        <aside className="min-w-0 md:col-span-2 lg:col-span-1">
          <GenerationHistory
            campaignId={campaignId}
            onReopen={handleReopen}
            refreshKey={historyVersion}
          />
        </aside>
      </main>
    </div>
  );
}
