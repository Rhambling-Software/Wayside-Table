/**
 * CampaignLore — campaign wiki / lore entries page.
 * GM can create, edit, and delete entries.  All members can read.
 */

import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useAuth } from "../hooks/useAuth.jsx";
import NavBar from "../components/NavBar.jsx";
import {
  fetchCampaign,
  fetchMembers,
  fetchLoreEntries,
  fetchLoreProposals,
  fetchLoreVersions,
  createLoreEntry,
  updateLoreEntry,
  deleteLoreEntry,
  approveLoreEntry,
} from "../api/campaigns.js";

const LORE_TYPES = [
  "player_character", "npc", "settlement", "country", "geography",
  "organization", "deity", "business", "historical_event", "artifact",
  "creature", "concept", "document",
];

const TYPE_LABELS = {
  player_character: "Player Character",
  npc:              "NPC",
  settlement:       "Settlement",
  country:          "Country",
  geography:        "Geography",
  organization:     "Organization",
  deity:            "Deity",
  business:         "Business",
  historical_event: "Historical Event",
  artifact:         "Artifact",
  creature:         "Creature",
  concept:          "Concept",
  document:         "Document",
};

const TYPE_COLOURS = {
  player_character: "text-cyan-400 bg-cyan-950 border-cyan-800",
  npc:              "text-sky-400 bg-sky-950 border-sky-800",
  settlement:       "text-emerald-400 bg-emerald-950 border-emerald-800",
  country:          "text-teal-400 bg-teal-950 border-teal-800",
  geography:        "text-green-400 bg-green-950 border-green-800",
  organization:     "text-violet-400 bg-violet-950 border-violet-800",
  deity:            "text-yellow-400 bg-yellow-950 border-yellow-800",
  business:         "text-orange-400 bg-orange-950 border-orange-800",
  historical_event: "text-rose-400 bg-rose-950 border-rose-800",
  artifact:         "text-amber-400 bg-amber-950 border-amber-800",
  creature:         "text-red-400 bg-red-950 border-red-800",
  concept:          "text-gray-400 bg-gray-900 border-gray-700",
  document:         "text-slate-400 bg-slate-900 border-slate-700",
};

function TypeBadge({ type }) {
  return (
    <span
      className={`inline-block rounded border px-2 py-0.5 text-xs font-medium ${TYPE_COLOURS[type] ?? TYPE_COLOURS.concept}`}
    >
      {TYPE_LABELS[type] ?? type}
    </span>
  );
}

const BLANK_FORM = { entry_type: "npc", title: "", pronouns: "", body: "", linked_session_id: "" };

export default function CampaignLore() {
  const { id: campaignId } = useParams();
  const { user } = useAuth();

  const [campaign, setCampaign] = useState(null);
  const [entries, setEntries] = useState([]);
  const [proposals, setProposals] = useState([]);
  const [members, setMembers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // filter
  const [activeType, setActiveType] = useState("all");
  const [searchTerm, setSearchTerm] = useState("");

  // create form
  const [showCreate, setShowCreate] = useState(false);
  const [createForm, setCreateForm] = useState(BLANK_FORM);
  const [createError, setCreateError] = useState(null);
  const [creating, setCreating] = useState(false);

  // edit form
  const [editingId, setEditingId] = useState(null);
  const [editForm, setEditForm] = useState(BLANK_FORM);
  const [editError, setEditError] = useState(null);
  const [saving, setSaving] = useState(false);

  // expanded entries
  const [expandedIds, setExpandedIds] = useState(new Set());

  // proposal inline editing
  const [editingProposalId, setEditingProposalId] = useState(null);
  const [proposalEditForm, setProposalEditForm] = useState(BLANK_FORM);
  const [proposalEditError, setProposalEditError] = useState(null);
  const [savingProposal, setSavingProposal] = useState(false);

  // version history
  const [versionsEntryId, setVersionsEntryId] = useState(null);
  const [versions, setVersions] = useState([]);
  const [versionsLoading, setVersionsLoading] = useState(false);

  useEffect(() => {
    Promise.all([
      fetchCampaign(campaignId),
      fetchLoreEntries(campaignId),
      fetchMembers(campaignId),
    ])
      .then(([c, e, m]) => {
        setCampaign(c);
        setEntries(e);
        setMembers(m);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [campaignId]);

  const isGm = members.some((m) => m.user_id === user?.id && m.role === "gm");

  useEffect(() => {
    if (!isGm) return;
    fetchLoreProposals(campaignId).then(setProposals).catch(() => {});
  }, [campaignId, isGm]);

  const searchLower = searchTerm.toLowerCase();
  const filtered = entries.filter(
    (e) =>
      (activeType === "all" || e.entry_type === activeType) &&
      (!searchLower ||
        e.title.toLowerCase().includes(searchLower) ||
        (e.body ?? "").toLowerCase().includes(searchLower))
  );

  function toggleExpand(id) {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });
  }

  async function handleCreate(e) {
    e.preventDefault();
    setCreateError(null);
    setCreating(true);
    try {
      const payload = {
        entry_type: createForm.entry_type,
        title: createForm.title.trim(),
        pronouns: createForm.entry_type === "npc" ? (createForm.pronouns.trim() || null) : null,
        body: createForm.body.trim(),
        linked_session_id: createForm.linked_session_id || null,
      };
      const created = await createLoreEntry(campaignId, payload);
      setEntries((prev) =>
        [...prev, created].sort((a, b) =>
          a.entry_type.localeCompare(b.entry_type) || a.title.localeCompare(b.title)
        )
      );
      setShowCreate(false);
      setCreateForm(BLANK_FORM);
    } catch (err) {
      setCreateError(err.message);
    } finally {
      setCreating(false);
    }
  }

  function startEdit(entry) {
    setEditingId(entry.id);
    setEditForm({
      entry_type: entry.entry_type,
      title: entry.title,
      pronouns: entry.pronouns ?? "",
      body: entry.body,
      linked_session_id: entry.linked_session_id ?? "",
    });
    setEditError(null);
  }

  async function handleSave(e) {
    e.preventDefault();
    setEditError(null);
    setSaving(true);
    try {
      const payload = {
        entry_type: editForm.entry_type,
        title: editForm.title.trim(),
        pronouns: editForm.entry_type === "npc" ? (editForm.pronouns.trim() || null) : null,
        body: editForm.body.trim(),
        linked_session_id: editForm.linked_session_id || null,
      };
      const updated = await updateLoreEntry(campaignId, editingId, payload);
      setEntries((prev) =>
        prev
          .map((en) => (en.id === editingId ? updated : en))
          .sort((a, b) =>
            a.entry_type.localeCompare(b.entry_type) || a.title.localeCompare(b.title)
          )
      );
      setEditingId(null);
    } catch (err) {
      setEditError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(id) {
    if (!confirm("Delete this lore entry? This cannot be undone.")) return;
    try {
      await deleteLoreEntry(campaignId, id);
      setEntries((prev) => prev.filter((e) => e.id !== id));
      if (editingId === id) setEditingId(null);
    } catch (err) {
      alert(err.message);
    }
  }

  function startEditProposal(p) {
    setEditingProposalId(p.id);
    setProposalEditForm({
      entry_type: p.entry_type,
      title: p.title,
      pronouns: p.pronouns ?? "",
      body: p.body,
      linked_session_id: p.linked_session_id ?? "",
    });
    setProposalEditError(null);
  }

  async function handleSaveProposalEdit(e) {
    e.preventDefault();
    setProposalEditError(null);
    setSavingProposal(true);
    try {
      const payload = {
        entry_type: proposalEditForm.entry_type,
        title: proposalEditForm.title.trim(),
        pronouns: proposalEditForm.entry_type === "npc" ? (proposalEditForm.pronouns.trim() || null) : null,
        body: proposalEditForm.body.trim(),
      };
      const updated = await updateLoreEntry(campaignId, editingProposalId, payload);
      setProposals((prev) => prev.map((p) => (p.id === editingProposalId ? updated : p)));
      setEditingProposalId(null);
    } catch (err) {
      setProposalEditError(err.message);
    } finally {
      setSavingProposal(false);
    }
  }

  async function handleApproveProposal(proposal) {
    try {
      const approved = await approveLoreEntry(campaignId, proposal.id);
      setProposals((prev) => prev.filter((p) => p.id !== proposal.id));
      if (proposal.proposed_for_entry_id) {
        // Update proposal: replace the existing entry in the list
        setEntries((prev) =>
          prev
            .map((e) => (e.id === approved.id ? approved : e))
            .sort((a, b) =>
              a.entry_type.localeCompare(b.entry_type) || a.title.localeCompare(b.title)
            )
        );
      } else {
        // New entry proposal: append to the list
        setEntries((prev) =>
          [...prev, approved].sort((a, b) =>
            a.entry_type.localeCompare(b.entry_type) || a.title.localeCompare(b.title)
          )
        );
      }
    } catch (err) {
      alert(err.message);
    }
  }

  async function handleDiscardProposal(id) {
    if (!confirm("Discard this proposal? This cannot be undone.")) return;
    try {
      await deleteLoreEntry(campaignId, id);
      setProposals((prev) => prev.filter((p) => p.id !== id));
    } catch (err) {
      alert(err.message);
    }
  }

  async function handleToggleVersions(entryId) {
    if (versionsEntryId === entryId) {
      setVersionsEntryId(null);
      setVersions([]);
      return;
    }
    setVersionsEntryId(entryId);
    setVersionsLoading(true);
    try {
      const v = await fetchLoreVersions(campaignId, entryId);
      setVersions(v);
    } catch (err) {
      alert(err.message);
    } finally {
      setVersionsLoading(false);
    }
  }

  async function handleRestoreVersion(entryId, version) {
    if (!confirm(`Restore to version from ${new Date(version.created_at).toLocaleString()}?`)) return;
    try {
      const updated = await updateLoreEntry(campaignId, entryId, {
        entry_type: version.entry_type,
        title: version.title,
        body: version.body,
      });
      setEntries((prev) =>
        prev.map((e) => (e.id === entryId ? updated : e))
          .sort((a, b) => a.entry_type.localeCompare(b.entry_type) || a.title.localeCompare(b.title))
      );
      setVersionsEntryId(null);
      setVersions([]);
    } catch (err) {
      alert(err.message);
    }
  }

  if (loading) {
    return (
      <div className="min-h-screen bg-white dark:bg-gray-950 text-gray-900 dark:text-white flex items-center justify-center">
        <p className="text-gray-500">Loading wiki…</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="min-h-screen bg-white dark:bg-gray-950 text-gray-900 dark:text-white flex items-center justify-center">
        <p className="text-red-400">{error}</p>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Link
            to={`/campaigns/${campaignId}`}
            className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition text-sm"
          >
            ← {campaign?.name ?? "Campaign"}
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <span className="font-semibold">Wiki</span>
        </div>
        <div className="flex items-center gap-3">
        {isGm && (
          <button
            onClick={() => { setShowCreate(true); setEditingId(null); }}
            className="rounded-lg bg-indigo-600 hover:bg-indigo-500 px-3 py-1.5 text-sm font-medium transition"
          >
            + New entry
          </button>
        )}
        <NavBar />
        </div>
      </header>

      <main className="mx-auto max-w-3xl px-6 py-8 space-y-6">

        {/* Create form */}
        {isGm && showCreate && (
          <div className="rounded-xl border border-indigo-800 bg-gray-50 dark:bg-gray-900 p-5">
            <h2 className="font-semibold mb-4">New lore entry</h2>
            <form onSubmit={handleCreate} className="space-y-3">
              <div className="flex gap-3">
                <div className="flex-1">
                  <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">Type</label>
                  <select
                    value={createForm.entry_type}
                    onChange={(e) => setCreateForm((f) => ({ ...f, entry_type: e.target.value }))}
                    className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm"
                  >
                    {LORE_TYPES.map((t) => (
                      <option key={t} value={t}>{TYPE_LABELS[t]}</option>
                    ))}
                  </select>
                </div>
                <div className="flex-[3]">
                  <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">Title</label>
                  <input
                    type="text"
                    required
                    value={createForm.title}
                    onChange={(e) => setCreateForm((f) => ({ ...f, title: e.target.value }))}
                    className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm"
                    placeholder="Entry title"
                  />
                </div>
              </div>
              {createForm.entry_type === "npc" && (
                <div>
                  <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">Pronouns</label>
                  <input
                    type="text"
                    value={createForm.pronouns}
                    onChange={(e) => setCreateForm((f) => ({ ...f, pronouns: e.target.value }))}
                    className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm"
                    placeholder="e.g. she/her, they/them"
                  />
                </div>
              )}
              <div>
                <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">Body</label>
                <textarea
                  required
                  rows={5}
                  value={createForm.body}
                  onChange={(e) => setCreateForm((f) => ({ ...f, body: e.target.value }))}
                  className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm resize-y"
                  placeholder="Describe this entry…"
                />
              </div>
              {createError && <p className="text-xs text-red-400">{createError}</p>}
              <div className="flex gap-2 justify-end">
                <button
                  type="button"
                  onClick={() => { setShowCreate(false); setCreateForm(BLANK_FORM); }}
                  className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:bg-gray-200 dark:hover:bg-gray-800 transition"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={creating}
                  className="rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-3 py-1.5 text-sm font-medium transition"
                >
                  {creating ? "Creating…" : "Create"}
                </button>
              </div>
            </form>
          </div>
        )}

        {/* Bot proposals queue (GM only) */}
        {isGm && proposals.length > 0 && (
          <div className="rounded-xl border border-amber-700 bg-amber-950/30 p-5">
            <h2 className="font-semibold mb-1 text-amber-300">
              Bot Proposals
              <span className="ml-2 rounded-full bg-amber-600 px-2 py-0.5 text-xs text-white">
                {proposals.length}
              </span>
            </h2>
            <p className="text-xs text-amber-500 mb-4">
              Lore entries suggested by the AI from session summaries and transcripts. Approve to add them to the wiki, or discard to remove them.
            </p>
            <div className="space-y-3">
              {proposals.map((p) => (
                <div key={p.id} className="rounded-lg border border-amber-800 bg-gray-900 p-4">
                  {editingProposalId === p.id ? (
                    <form onSubmit={handleSaveProposalEdit} className="space-y-3">
                      <div className="flex gap-3">
                        <div className="flex-1">
                          <label className="block text-xs text-gray-400 mb-1">Type</label>
                          <select
                            value={proposalEditForm.entry_type}
                            onChange={(e) => setProposalEditForm((f) => ({ ...f, entry_type: e.target.value }))}
                            className="w-full rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 text-sm"
                          >
                            {LORE_TYPES.map((t) => (
                              <option key={t} value={t}>{TYPE_LABELS[t]}</option>
                            ))}
                          </select>
                        </div>
                        <div className="flex-[3]">
                          <label className="block text-xs text-gray-400 mb-1">Title</label>
                          <input
                            type="text"
                            required
                            value={proposalEditForm.title}
                            onChange={(e) => setProposalEditForm((f) => ({ ...f, title: e.target.value }))}
                            className="w-full rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 text-sm"
                          />
                        </div>
                      </div>
                      {proposalEditForm.entry_type === "npc" && (
                        <div>
                          <label className="block text-xs text-gray-400 mb-1">Pronouns</label>
                          <input
                            type="text"
                            value={proposalEditForm.pronouns}
                            onChange={(e) => setProposalEditForm((f) => ({ ...f, pronouns: e.target.value }))}
                            className="w-full rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 text-sm"
                            placeholder="e.g. she/her, they/them"
                          />
                        </div>
                      )}
                      <div>
                        <label className="block text-xs text-gray-400 mb-1">Body</label>
                        <textarea
                          required
                          rows={5}
                          value={proposalEditForm.body}
                          onChange={(e) => setProposalEditForm((f) => ({ ...f, body: e.target.value }))}
                          className="w-full rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 text-sm resize-y"
                        />
                      </div>
                      {proposalEditError && <p className="text-xs text-red-400">{proposalEditError}</p>}
                      <div className="flex gap-2 justify-end">
                        <button
                          type="button"
                          onClick={() => setEditingProposalId(null)}
                          className="rounded-lg border border-gray-700 px-3 py-1.5 text-xs hover:bg-gray-800 transition"
                        >
                          Cancel
                        </button>
                        <button
                          type="submit"
                          disabled={savingProposal}
                          className="rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-3 py-1.5 text-xs font-medium transition"
                        >
                          {savingProposal ? "Saving…" : "Save"}
                        </button>
                      </div>
                    </form>
                  ) : (
                    <>
                      <div className="flex items-center gap-2 mb-2">
                        <TypeBadge type={p.entry_type} />
                        {p.proposed_for_entry_id && (
                          <span className="inline-block rounded border border-sky-800 bg-sky-950 px-2 py-0.5 text-xs font-medium text-sky-300">
                            Update
                          </span>
                        )}
                        <span className="font-medium text-sm">{p.title}</span>
                        {p.entry_type === "npc" && p.pronouns && (
                          <span className="text-xs text-gray-500">({p.pronouns})</span>
                        )}
                      </div>
                      <p className="text-sm text-gray-300 whitespace-pre-wrap mb-3">{p.body}</p>
                      <div className="flex gap-3">
                        <button
                          onClick={() => handleApproveProposal(p)}
                          className="rounded-lg bg-emerald-700 hover:bg-emerald-600 px-3 py-1.5 text-xs font-medium transition"
                        >
                          Approve
                        </button>
                        <button
                          onClick={() => startEditProposal(p)}
                          className="rounded-lg border border-indigo-800 text-indigo-400 hover:bg-indigo-950/40 px-3 py-1.5 text-xs font-medium transition"
                        >
                          Edit
                        </button>
                        <button
                          onClick={() => handleDiscardProposal(p.id)}
                          className="rounded-lg border border-red-800 text-red-400 hover:bg-red-950 px-3 py-1.5 text-xs font-medium transition"
                        >
                          Discard
                        </button>
                      </div>
                    </>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Search */}
        <div className="relative">
          <input
            type="search"
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            placeholder="Search titles and content…"
            className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-3 py-2 text-sm text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </div>

        {/* Type filter */}
        <div className="flex flex-wrap gap-2">
          {["all", ...LORE_TYPES].map((t) => (
            <button
              key={t}
              onClick={() => setActiveType(t)}
              className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                activeType === t
                  ? "border-indigo-600 bg-indigo-600 text-white"
                  : "border-gray-300 dark:border-gray-700 text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500 hover:text-gray-900 dark:hover:text-white"
              }`}
            >
              {t === "all" ? "All" : TYPE_LABELS[t]}
              {t !== "all" && (
                <span className="ml-1 text-gray-500 dark:text-gray-500">
                  ({entries.filter((e) => e.entry_type === t).length})
                </span>
              )}
            </button>
          ))}
        </div>

        {/* Entry list */}
        {filtered.length === 0 ? (
          <p className="text-sm text-gray-500">
            {entries.length === 0
              ? isGm
                ? "No lore entries yet. Use \"+ New entry\" to add the first one."
                : "No lore entries yet."
              : searchLower
              ? `No entries match "${searchTerm}".`
              : "No entries in this category."}
          </p>
        ) : (
          <div className="space-y-3">
            {filtered.map((entry) => (
              <div
                key={entry.id}
                className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 overflow-hidden"
              >
                {editingId === entry.id ? (
                  /* ── Edit form ── */
                  <form onSubmit={handleSave} className="p-5 space-y-3">
                    <div className="flex gap-3">
                      <div className="flex-1">
                        <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">Type</label>
                        <select
                          value={editForm.entry_type}
                          onChange={(e) => setEditForm((f) => ({ ...f, entry_type: e.target.value }))}
                          className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm"
                        >
                          {LORE_TYPES.map((t) => (
                            <option key={t} value={t}>{TYPE_LABELS[t]}</option>
                          ))}
                        </select>
                      </div>
                      <div className="flex-[3]">
                        <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">Title</label>
                        <input
                          type="text"
                          required
                          value={editForm.title}
                          onChange={(e) => setEditForm((f) => ({ ...f, title: e.target.value }))}
                          className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm"
                        />
                      </div>
                    </div>
                    {editForm.entry_type === "npc" && (
                      <div>
                        <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">Pronouns</label>
                        <input
                          type="text"
                          value={editForm.pronouns}
                          onChange={(e) => setEditForm((f) => ({ ...f, pronouns: e.target.value }))}
                          className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm"
                          placeholder="e.g. she/her, they/them"
                        />
                      </div>
                    )}
                    <div>
                      <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">Body</label>
                      <textarea
                        required
                        rows={5}
                        value={editForm.body}
                        onChange={(e) => setEditForm((f) => ({ ...f, body: e.target.value }))}
                        className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm resize-y"
                      />
                    </div>
                    {editError && <p className="text-xs text-red-400">{editError}</p>}
                    <div className="flex gap-2 justify-end">
                      <button
                        type="button"
                        onClick={() => setEditingId(null)}
                        className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:bg-gray-200 dark:hover:bg-gray-800 transition"
                      >
                        Cancel
                      </button>
                      <button
                        type="submit"
                        disabled={saving}
                        className="rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-3 py-1.5 text-sm font-medium transition"
                      >
                        {saving ? "Saving…" : "Save"}
                      </button>
                    </div>
                  </form>
                ) : (
                  /* ── Read view ── */
                  <>
                    <button
                      onClick={() => toggleExpand(entry.id)}
                      className="w-full flex items-center gap-3 px-5 py-4 text-left hover:bg-gray-200/40 dark:hover:bg-gray-800/40 transition"
                    >
                      <TypeBadge type={entry.entry_type} />
                      <span className="flex-1 font-medium">{entry.title}</span>
                      {entry.entry_type === "npc" && entry.pronouns && (
                        <span className="text-xs text-gray-500 dark:text-gray-500 font-normal">({entry.pronouns})</span>
                      )}
                      <span className="text-gray-500 dark:text-gray-600 text-sm">
                        {expandedIds.has(entry.id) ? "▲" : "▼"}
                      </span>
                    </button>

                    {expandedIds.has(entry.id) && (
                      <div className="border-t border-gray-200 dark:border-gray-800 px-5 pb-5 pt-4">
                        <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{entry.body}</p>
                        {isGm && (
                          <>
                            <div className="flex gap-3 mt-4">
                              <button
                                onClick={() => startEdit(entry)}
                                className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                              >
                                Edit
                              </button>
                              <button
                                onClick={() => handleToggleVersions(entry.id)}
                                className="text-xs text-gray-500 hover:text-gray-300 transition"
                              >
                                {versionsEntryId === entry.id ? "Hide history" : "History"}
                              </button>
                              <button
                                onClick={() => handleDelete(entry.id)}
                                className="text-xs text-red-500 hover:text-red-400 transition"
                              >
                                Delete
                              </button>
                            </div>
                            {versionsEntryId === entry.id && (
                              <div className="mt-3 border-t border-gray-200 dark:border-gray-800 pt-3">
                                {versionsLoading ? (
                                  <p className="text-xs text-gray-500">Loading…</p>
                                ) : versions.length === 0 ? (
                                  <p className="text-xs text-gray-500">No edit history yet.</p>
                                ) : (
                                  <div className="space-y-2">
                                    <p className="text-xs font-medium text-gray-500 uppercase tracking-wide mb-2">Edit history</p>
                                    {versions.map((v) => (
                                      <div key={v.id} className="rounded-lg border border-gray-200 dark:border-gray-800 p-3">
                                        <div className="flex items-center justify-between mb-1">
                                          <span className="text-xs text-gray-500">{new Date(v.created_at).toLocaleString()}</span>
                                          <button
                                            onClick={() => handleRestoreVersion(entry.id, v)}
                                            className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                                          >
                                            Restore
                                          </button>
                                        </div>
                                        <p className="text-xs text-gray-600 dark:text-gray-400 line-clamp-3 whitespace-pre-wrap">{v.body}</p>
                                      </div>
                                    ))}
                                  </div>
                                )}
                              </div>
                            )}
                          </>
                        )}
                      </div>
                    )}
                  </>
                )}
              </div>
            ))}
          </div>
        )}
      </main>
    </div>
  );
}
