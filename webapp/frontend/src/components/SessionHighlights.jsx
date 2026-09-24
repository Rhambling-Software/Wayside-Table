/**
 * SessionHighlights — quotes and memorable moments panel for a session
 * (#116).
 *
 * The backend gates visibility server-side: a GM's `GET .../highlights`
 * returns every row (approved + draft), a non-GM member's returns only
 * `approved: true` rows. This component simply renders whatever it
 * receives — it never filters by `approved` itself. The only client-side
 * use of `approved` is cosmetic: flagging a still-unapproved row with a
 * "Draft" badge, which in practice only a GM will ever see (a non-GM never
 * receives an unapproved row to begin with).
 *
 * Write access (add/edit/delete) is GM-only; the backend also enforces this
 * (403 for non-GMs), surfaced here via `err.message`.
 *
 * There is no per-highlight approve endpoint, and this does not invent one:
 * approving the *session's summary* is what publishes every highlight on it,
 * in a single UPDATE (`POST /api/sessions/{id}/approve`). The draft badge used
 * to say only "not yet visible to players", which named the state and not the
 * thing that changes it — and the control that changes it is already on this
 * page, in the audio/summary section above (#382).
 */

import { useEffect, useState } from "react";
import {
  createHighlight,
  deleteHighlight,
  fetchSessionHighlights,
  updateHighlight,
} from "../api/highlights.js";

const EMPTY_FORM = { kind: "quote", speaker: "", text: "", timestamp_ref: "" };

function toPayload(form) {
  return {
    kind: form.kind,
    speaker: form.kind === "quote" ? form.speaker.trim() || null : null,
    text: form.text.trim(),
    timestamp_ref: form.timestamp_ref.trim() || null,
  };
}

export default function SessionHighlights({ sessionId, isGm }) {
  const [highlights, setHighlights] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [actionError, setActionError] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    fetchSessionHighlights(sessionId, { signal })
      .then((rows) => setHighlights(rows ?? []))
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, [sessionId]);

  // ── Add form ──────────────────────────────────────────────────────────
  const [showAddForm, setShowAddForm] = useState(false);
  const [addForm, setAddForm] = useState(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [addError, setAddError] = useState(null);

  const handleCreate = async (e) => {
    e.preventDefault();
    if (!addForm.text.trim()) return;
    setSaving(true);
    setAddError(null);
    try {
      const created = await createHighlight(sessionId, toPayload(addForm));
      setHighlights((prev) => [...prev, created]);
      setAddForm(EMPTY_FORM);
      setShowAddForm(false);
    } catch (err) {
      setAddError(err.message);
    } finally {
      setSaving(false);
    }
  };

  // ── Inline edit ───────────────────────────────────────────────────────
  const [editingId, setEditingId] = useState(null);
  const [editForm, setEditForm] = useState(EMPTY_FORM);
  const [savingEdit, setSavingEdit] = useState(false);

  const startEdit = (row) => {
    setEditingId(row.id);
    setEditForm({
      kind: row.kind,
      speaker: row.speaker ?? "",
      text: row.text,
      timestamp_ref: row.timestamp_ref ?? "",
    });
    setActionError(null);
  };

  const handleSaveEdit = async (e, id) => {
    e.preventDefault();
    setSavingEdit(true);
    setActionError(null);
    try {
      const updated = await updateHighlight(sessionId, id, toPayload(editForm));
      setHighlights((prev) => prev.map((h) => (h.id === id ? updated : h)));
      setEditingId(null);
    } catch (err) {
      setActionError(err.message);
    } finally {
      setSavingEdit(false);
    }
  };

  const handleDelete = async (id) => {
    if (!confirm("Delete this highlight?")) return;
    setActionError(null);
    try {
      await deleteHighlight(sessionId, id);
      setHighlights((prev) => prev.filter((h) => h.id !== id));
    } catch (err) {
      setActionError(err.message);
    }
  };

  if (loading) {
    return (
      <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4">
        <p className="text-sm text-gray-500">Loading highlights…</p>
      </section>
    );
  }

  // Non-GMs only ever see approved rows; if there aren't any, there's
  // nothing worth a whole panel for. GMs still get the panel (with just the
  // add control) so they can record highlights manually — e.g. for a
  // session that predates this feature.
  if (highlights.length === 0 && !isGm) {
    return null;
  }

  const draftCount = highlights.filter((h) => h.approved === false).length;

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">Highlights</h3>
        {isGm && !showAddForm && (
          <button
            type="button"
            onClick={() => setShowAddForm(true)}
            className="text-xs text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300 transition"
          >
            + Add highlight
          </button>
        )}
      </div>

      {error && <p className="text-sm text-red-400">{error}</p>}
      {actionError && <p className="text-sm text-red-400">{actionError}</p>}

      {draftCount > 0 && (
        <p className="text-xs text-gray-500 dark:text-gray-500">
          {draftCount === 1
            ? "One of these is still a draft."
            : `${draftCount} of these are still drafts.`}{" "}
          Approving the session summary — in the recording section above —
          publishes them to the party, so edit or delete anything you would
          rather they did not see first.
        </p>
      )}

      {isGm && showAddForm && (
        <form onSubmit={handleCreate} className="rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 p-3 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={addForm.kind}
              onChange={(e) => setAddForm((f) => ({ ...f, kind: e.target.value }))}
              className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              <option value="quote">Quote</option>
              <option value="moment">Moment</option>
            </select>
            {addForm.kind === "quote" && (
              <input
                placeholder="Speaker"
                value={addForm.speaker}
                onChange={(e) => setAddForm((f) => ({ ...f, speaker: e.target.value }))}
                className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            )}
            <input
              placeholder="Timestamp (optional, e.g. 1:23:45)"
              value={addForm.timestamp_ref}
              onChange={(e) => setAddForm((f) => ({ ...f, timestamp_ref: e.target.value }))}
              className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <textarea
            required
            placeholder={addForm.kind === "quote" ? "What was said…" : "What happened…"}
            rows={2}
            value={addForm.text}
            onChange={(e) => setAddForm((f) => ({ ...f, text: e.target.value }))}
            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
          />
          {addError && <p className="text-xs text-red-400">{addError}</p>}
          <div className="flex gap-2 justify-end">
            <button
              type="button"
              onClick={() => { setShowAddForm(false); setAddError(null); }}
              className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
            >
              {saving ? "Saving…" : "Add"}
            </button>
          </div>
        </form>
      )}

      {highlights.length === 0 ? (
        <p className="text-sm text-gray-500 dark:text-gray-600">No highlights recorded yet.</p>
      ) : (
        <ul className="space-y-2">
          {highlights.map((row) => (
            <li
              key={row.id}
              className="rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 p-3"
            >
              {editingId === row.id ? (
                <form onSubmit={(e) => handleSaveEdit(e, row.id)} className="space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <select
                      value={editForm.kind}
                      onChange={(e) => setEditForm((f) => ({ ...f, kind: e.target.value }))}
                      className="rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                    >
                      <option value="quote">Quote</option>
                      <option value="moment">Moment</option>
                    </select>
                    {editForm.kind === "quote" && (
                      <input
                        placeholder="Speaker"
                        value={editForm.speaker}
                        onChange={(e) => setEditForm((f) => ({ ...f, speaker: e.target.value }))}
                        className="rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                      />
                    )}
                    <input
                      placeholder="Timestamp"
                      value={editForm.timestamp_ref}
                      onChange={(e) => setEditForm((f) => ({ ...f, timestamp_ref: e.target.value }))}
                      className="rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                    />
                  </div>
                  <textarea
                    required
                    rows={2}
                    value={editForm.text}
                    onChange={(e) => setEditForm((f) => ({ ...f, text: e.target.value }))}
                    className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500 resize-none"
                  />
                  <div className="flex gap-2 justify-end">
                    <button type="button" onClick={() => setEditingId(null)} className="text-xs text-gray-500 hover:text-gray-300 transition">
                      Cancel
                    </button>
                    <button type="submit" disabled={savingEdit} className="text-xs text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300 disabled:opacity-50 transition">
                      {savingEdit ? "Saving…" : "Save"}
                    </button>
                  </div>
                </form>
              ) : (
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-[10px] uppercase tracking-wide text-gray-500">
                        {row.kind === "quote" ? "Quote" : "Moment"}
                      </span>
                      {row.approved === false && (
                        <span className="rounded-full bg-amber-600/20 text-amber-500 px-1.5 py-0.5 text-[10px] font-medium">
                          Draft — publishes when the session summary is approved
                        </span>
                      )}
                      {row.timestamp_ref && (
                        <span className="text-xs text-gray-500">{row.timestamp_ref}</span>
                      )}
                    </div>
                    {row.kind === "quote" ? (
                      <p className="text-sm mt-1">
                        “{row.text}”{row.speaker && <span className="text-gray-500"> — {row.speaker}</span>}
                      </p>
                    ) : (
                      <p className="text-sm mt-1">{row.text}</p>
                    )}
                  </div>
                  {isGm && (
                    <div className="flex items-center gap-2 shrink-0">
                      <button type="button" onClick={() => startEdit(row)} className="text-xs text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300 transition">
                        Edit
                      </button>
                      <button type="button" onClick={() => handleDelete(row.id)} className="text-xs text-red-400 hover:text-red-300 transition">
                        Delete
                      </button>
                    </div>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
