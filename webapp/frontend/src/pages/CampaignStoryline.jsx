/**
 * CampaignStoryline — the living campaign narrative.
 *
 * Layout mirrors WikiArticle: left category sidebar, main prose area.
 * The storyline replaces the card list as the wiki landing page default.
 *
 * URL: /campaigns/:id/wiki  (the default wiki landing)
 */

import { useEffect, useState, useCallback } from "react";
import { Link, useParams } from "react-router-dom";
import { useAuth } from "../hooks/useAuth.jsx";
import NavBar from "../components/NavBar.jsx";
import {
  fetchCampaign,
  fetchMembers,
  fetchLoreEntries,
  fetchStoryline,
  updateStoryline,
  regenerateStoryline,
  appendStorylineChapter,
  fetchLoreProposals,
  updateLoreEntry,
  deleteLoreEntry,
  approveLoreEntry,
  fetchRelationshipProposals,
  deleteRelationship,
  approveRelationship,
} from "../api/campaigns.js";
import { fetchSessions } from "../api/sessions.js";

// ── Constants (shared with WikiArticle) ───────────────────────────────────────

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

// ── Sidebar section (same as WikiArticle) ─────────────────────────────────────

function SidebarSection({ type, entries, campaignId, isOpen, onToggle }) {
  return (
    <div>
      <button
        onClick={onToggle}
        className="w-full flex items-center justify-between rounded-lg px-2 py-1.5 text-sm text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-white transition"
      >
        <span className="font-medium">{TYPE_LABELS[type] ?? type}</span>
        <span className="text-xs text-gray-500">{isOpen ? "▴" : "▾"} {entries.length}</span>
      </button>
      {isOpen && (
        <ul className="mt-0.5 ml-2 space-y-0.5">
          {entries.map((e) => (
            <li key={e.id}>
              <Link
                to={`/campaigns/${campaignId}/wiki/${e.id}`}
                className="block rounded px-2 py-1 text-xs text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-white truncate transition"
              >
                {e.title}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ── Narrative style picker ─────────────────────────────────────────────────────

const STYLE_PRESETS = [
  "epic fantasy prose",
  "neutral chronicle",
  "in-world historian",
  "bardic tale",
  "newspaper report",
];

function StylePicker({ value, onChange }) {
  return (
    <div className="flex flex-col gap-1.5">
      <label className="text-xs text-gray-500 font-medium">Narrative style</label>
      <input
        type="text"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        list="style-presets"
        className="rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2.5 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
        placeholder="e.g. epic fantasy prose"
      />
      <datalist id="style-presets">
        {STYLE_PRESETS.map((s) => <option key={s} value={s} />)}
      </datalist>
    </div>
  );
}

// ── Proposal sub-components ───────────────────────────────────────────────────

function TypeBadge({ type }) {
  return (
    <span className={`inline-block rounded border px-2 py-0.5 text-xs font-medium ${TYPE_COLOURS[type] ?? TYPE_COLOURS.concept}`}>
      {TYPE_LABELS[type] ?? type}
    </span>
  );
}

function ProposalEditForm({ form, onChange, onSubmit, onCancel, error, saving }) {
  const showPronouns = form.entry_type === "npc" || form.entry_type === "player_character";
  return (
    <form onSubmit={onSubmit} className="space-y-3">
      <div className="grid gap-3 md:grid-cols-[10rem_1fr]">
        <label className="text-xs font-medium text-gray-400 pt-2">Entry type</label>
        <select
          value={form.entry_type}
          onChange={(e) => onChange({ ...form, entry_type: e.target.value })}
          className="rounded border border-gray-700 bg-gray-800 px-2.5 py-1.5 text-sm"
        >
          {LORE_TYPES.map((t) => (
            <option key={t} value={t}>{TYPE_LABELS[t] ?? t}</option>
          ))}
        </select>

        <label className="text-xs font-medium text-gray-400 pt-2">Name</label>
        <input
          required
          value={form.title}
          onChange={(e) => onChange({ ...form, title: e.target.value })}
          className="rounded border border-gray-700 bg-gray-800 px-2.5 py-1.5 text-sm"
        />

        {showPronouns && (
          <>
            <label className="text-xs font-medium text-gray-400 pt-2">Pronouns</label>
            <input
              value={form.pronouns}
              onChange={(e) => onChange({ ...form, pronouns: e.target.value })}
              placeholder="e.g. they/them"
              className="rounded border border-gray-700 bg-gray-800 px-2.5 py-1.5 text-sm"
            />
          </>
        )}
      </div>

      <div>
        <label className="block text-xs font-medium text-gray-400 mb-1">Body</label>
        <textarea
          required
          rows={6}
          value={form.body}
          onChange={(e) => onChange({ ...form, body: e.target.value })}
          className="w-full rounded border border-gray-700 bg-gray-800 px-2.5 py-1.5 text-sm resize-y"
        />
      </div>

      {error && <p className="text-xs text-red-400">{error}</p>}

      <div className="flex gap-2 justify-end">
        <button
          type="button"
          onClick={onCancel}
          className="rounded border border-gray-700 px-3 py-1.5 text-xs hover:bg-gray-800 transition"
        >
          Cancel
        </button>
        <button
          type="submit"
          disabled={saving}
          className="rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-3 py-1.5 text-xs font-medium transition"
        >
          {saving ? "Saving…" : "Save"}
        </button>
      </div>
    </form>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function CampaignStoryline() {
  const { id: campaignId } = useParams();
  const { user } = useAuth();

  const [campaign, setCampaign] = useState(null);
  const [members, setMembers] = useState([]);
  const [allEntries, setAllEntries] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [storyline, setStoryline] = useState(null); // null = not found yet
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // Edit mode state
  const [editing, setEditing] = useState(false);
  const [editBody, setEditBody] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(null);

  // Action feedback
  const [actionMsg, setActionMsg] = useState(null);
  const [actionBusy, setActionBusy] = useState(false);

  // Proposals (GM only)
  const [proposals, setProposals] = useState([]);
  const [relProposals, setRelProposals] = useState([]);
  const [editingProposalId, setEditingProposalId] = useState(null);
  const [proposalEditForm, setProposalEditForm] = useState({ entry_type: "npc", title: "", pronouns: "", body: "" });
  const [proposalEditError, setProposalEditError] = useState(null);
  const [savingProposal, setSavingProposal] = useState(false);

  // Sidebar
  const [openSections, setOpenSections] = useState(() => {
    try {
      const stored = sessionStorage.getItem("wikiSidebarOpen");
      return stored ? new Set(JSON.parse(stored)) : new Set(LORE_TYPES);
    } catch {
      return new Set(LORE_TYPES);
    }
  });

  function toggleSection(type) {
    setOpenSections((prev) => {
      const next = new Set(prev);
      next.has(type) ? next.delete(type) : next.add(type);
      try { sessionStorage.setItem("wikiSidebarOpen", JSON.stringify([...next])); } catch {}
      return next;
    });
  }

  useEffect(() => {
    setLoading(true);
    setError(null);
    Promise.all([
      fetchCampaign(campaignId),
      fetchMembers(campaignId),
      fetchLoreEntries(campaignId),
      fetchSessions(campaignId),
      fetchStoryline(campaignId).catch((e) => {
        // 404 = no storyline yet; anything else is a real error
        if (e.message?.includes("404") || e.message?.includes("No storyline")) return null;
        throw e;
      }),
    ])
      .then(([c, m, entries, sess, sl]) => {
        setCampaign(c);
        setMembers(m);
        setAllEntries(entries);
        setSessions(sess ?? []);
        setStoryline(sl);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [campaignId]);

  const isGm = members.some((m) => m.user_id === user?.id && m.role === "gm");

  useEffect(() => {
    if (!isGm) return;
    fetchLoreProposals(campaignId).then(setProposals).catch(() => {});
    fetchRelationshipProposals(campaignId).then(setRelProposals).catch(() => {});
  }, [campaignId, isGm]);

  const entryById = Object.fromEntries(allEntries.map((e) => [e.id, e]));

  // Proposal handlers
  function startEditProposal(p) {
    setEditingProposalId(p.id);
    setProposalEditForm({ entry_type: p.entry_type, title: p.title, pronouns: p.pronouns ?? "", body: p.body ?? "" });
    setProposalEditError(null);
  }

  async function handleSaveProposalEdit(e) {
    e.preventDefault();
    setProposalEditError(null);
    setSavingProposal(true);
    try {
      const showPronouns = proposalEditForm.entry_type === "npc" || proposalEditForm.entry_type === "player_character";
      const updated = await updateLoreEntry(campaignId, editingProposalId, {
        entry_type: proposalEditForm.entry_type,
        title: proposalEditForm.title.trim(),
        pronouns: showPronouns ? (proposalEditForm.pronouns.trim() || null) : null,
        body: proposalEditForm.body.trim(),
      });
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
      setAllEntries((prev) => {
        const without = prev.filter((e) => e.id !== approved.id);
        return [...without, approved].sort((a, b) => a.title.localeCompare(b.title));
      });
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

  async function handleApproveRelProposal(rel) {
    try {
      await approveRelationship(campaignId, rel.id);
      setRelProposals((prev) => prev.filter((r) => r.id !== rel.id));
    } catch (err) {
      alert(err.message);
    }
  }

  async function handleDiscardRelProposal(id) {
    if (!confirm("Discard this relationship proposal?")) return;
    try {
      await deleteRelationship(campaignId, id);
      setRelProposals((prev) => prev.filter((r) => r.id !== id));
    } catch (err) {
      alert(err.message);
    }
  }

  // Can only generate if there's at least one completed session with a summary.
  const hasGeneratableSessions = sessions.some(
    (s) => s.status === "completed" && s.has_summary
  );

  // Group entries by type for sidebar
  const byType = {};
  for (const e of allEntries) {
    if (!byType[e.entry_type]) byType[e.entry_type] = [];
    byType[e.entry_type].push(e);
  }
  for (const type of LORE_TYPES) {
    if (byType[type]) byType[type].sort((a, b) => a.title.localeCompare(b.title));
  }

  function openEdit() {
    setEditBody(storyline?.body ?? "");
    setSaveError(null);
    setEditing(true);
  }

  async function handleSave(e) {
    e.preventDefault();
    setSaving(true);
    setSaveError(null);
    try {
      const updated = await updateStoryline(campaignId, {
        body: editBody,
      });
      setStoryline(updated);
      setEditing(false);
    } catch (err) {
      setSaveError(err.message);
    } finally {
      setSaving(false);
    }
  }

  const doAction = useCallback(async (fn, successMsg) => {
    setActionBusy(true);
    setActionMsg(null);
    try {
      await fn();
      setActionMsg({ type: "ok", text: successMsg });
    } catch (err) {
      setActionMsg({ type: "err", text: err.message });
    } finally {
      setActionBusy(false);
    }
  }, []);

  // ── Loading / error ────────────────────────────────────────────────────────

  if (loading) {
    return (
      <div className="min-h-screen bg-white dark:bg-gray-950 flex items-center justify-center">
        <p className="text-gray-500">Loading storyline…</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="min-h-screen bg-white dark:bg-gray-950 flex items-center justify-center">
        <p className="text-red-400">{error}</p>
      </div>
    );
  }

  // ── Render ─────────────────────────────────────────────────────────────────

  return (
    <div className="min-h-screen bg-white dark:bg-gray-950 text-gray-900 dark:text-white">

      {/* Header */}
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-2 text-sm flex-wrap">
          <Link
            to={`/campaigns/${campaignId}`}
            className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition"
          >
            {campaign?.name ?? "Campaign"}
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <span className="font-semibold">Wiki</span>
        </div>
        <NavBar />
      </header>

      <div className="flex min-h-[calc(100vh-61px)]">

        {/* Left sidebar */}
        <aside className="hidden md:flex flex-col w-52 shrink-0 border-r border-gray-200 dark:border-gray-800 py-6 px-3 gap-1 overflow-y-auto">
          <p className="text-xs font-semibold text-gray-500 uppercase tracking-wider px-2 mb-2">Wiki</p>

          {/* Storyline — current page */}
          <div className="w-full flex items-center justify-between rounded-lg px-2 py-1.5 text-sm font-semibold text-indigo-600 dark:text-indigo-400 bg-indigo-50 dark:bg-indigo-950/40 mb-1 cursor-default">
            <span>Campaign Story</span>
          </div>

          <p className="text-xs font-semibold text-gray-500 uppercase tracking-wider px-2 mb-1 mt-3">Categories</p>
          {LORE_TYPES.filter((t) => byType[t]?.length > 0).map((t) => (
            <SidebarSection
              key={t}
              type={t}
              entries={byType[t]}
              campaignId={campaignId}
              isOpen={openSections.has(t)}
              onToggle={() => toggleSection(t)}
            />
          ))}
        </aside>

        {/* Main content */}
        <main className="flex-1 min-w-0 px-6 py-8 max-w-4xl mx-auto">

          {/* Title + controls */}
          <div className="border-b border-gray-200 dark:border-gray-700 pb-4 mb-6 flex items-start justify-between gap-4 flex-wrap">
            <div>
              <h1 className="text-2xl font-bold">Campaign Story</h1>
            </div>

            {isGm && (
              <div className="flex flex-wrap gap-2 shrink-0">
                {!editing && (
                  <>
                    <button
                      onClick={openEdit}
                      className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:bg-gray-100 dark:hover:bg-gray-800 transition"
                    >
                      Edit
                    </button>
                    <button
                      disabled={actionBusy || !hasGeneratableSessions}
                      title={!hasGeneratableSessions ? "No completed sessions with summaries yet" : undefined}
                      onClick={() => doAction(() => appendStorylineChapter(campaignId), "Chapter append queued — refresh in a moment.")}
                      className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:bg-gray-100 dark:hover:bg-gray-800 disabled:opacity-50 disabled:cursor-not-allowed transition"
                    >
                      {actionBusy ? "Working…" : "Append chapter"}
                    </button>
                    <button
                      disabled={actionBusy || !hasGeneratableSessions}
                      title={!hasGeneratableSessions ? "No completed sessions with summaries yet" : undefined}
                      onClick={() => doAction(() => regenerateStoryline(campaignId), "Full regeneration queued — refresh in a moment.")}
                      className="rounded-lg border border-red-800 text-red-400 px-3 py-1.5 text-xs hover:bg-red-950/30 disabled:opacity-50 disabled:cursor-not-allowed transition"
                    >
                      {actionBusy ? "Working…" : "Full regenerate"}
                    </button>
                  </>
                )}
              </div>
            )}
          </div>

          {/* Action feedback */}
          {actionMsg && (
            <div className={`mb-4 rounded-lg px-4 py-2 text-sm ${actionMsg.type === "ok" ? "bg-green-950/30 text-green-400" : "bg-red-950/30 text-red-400"}`}>
              {actionMsg.text}
            </div>
          )}

          {/* Edit form */}
          {editing && (
            <form onSubmit={handleSave} className="mb-8 space-y-4 rounded-xl border border-gray-200 dark:border-gray-700 p-5">
              <div className="flex flex-col gap-1.5">
                <label className="text-xs text-gray-500 font-medium">Narrative text</label>
                <textarea
                  value={editBody}
                  onChange={(e) => setEditBody(e.target.value)}
                  rows={20}
                  className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-3 py-2 text-sm leading-relaxed font-mono focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-y"
                  placeholder="The story begins…"
                />
              </div>
              {saveError && <p className="text-xs text-red-400">{saveError}</p>}
              <div className="flex gap-3 justify-end">
                <button
                  type="button"
                  onClick={() => setEditing(false)}
                  className="text-sm text-gray-500 hover:text-gray-300 transition"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={saving}
                  className="rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-4 py-1.5 text-sm font-medium transition"
                >
                  {saving ? "Saving…" : "Save"}
                </button>
              </div>
            </form>
          )}

          {/* Storyline body or placeholder */}
          {!editing && (
            storyline?.body ? (
              <div className="prose prose-sm dark:prose-invert max-w-none">
                {storyline.body.split("\n\n").map((para, i) => {
                  const trimmed = para.trim();
                  if (!trimmed) return null;
                  const isChapter = /^Chapter\s+\d+\s+[—–-]/i.test(trimmed);
                  return isChapter ? (
                    <h2 key={i} className="text-lg font-semibold text-gray-900 dark:text-gray-100 mt-8 mb-3 first:mt-0">
                      {trimmed}
                    </h2>
                  ) : (
                    <p key={i} className="text-base text-gray-800 dark:text-gray-200 leading-loose mb-5 whitespace-pre-wrap">
                      {trimmed}
                    </p>
                  );
                })}
              </div>
            ) : (
              <div className="rounded-xl border border-dashed border-gray-300 dark:border-gray-700 px-8 py-12 text-center">
                <p className="text-gray-500 mb-2">No campaign story yet.</p>
                {isGm ? (
                  hasGeneratableSessions ? (
                    <p className="text-sm text-gray-400">
                      Use <span className="font-medium">Append chapter</span> or <span className="font-medium">Full regenerate</span> above to generate the first chapter,
                      or complete a session and it will be generated automatically.
                    </p>
                  ) : (
                    <p className="text-sm text-gray-400">
                      The story is generated from session summaries. Complete a session recording first —
                      once a summary is available, the story will generate automatically.
                    </p>
                  )
                ) : (
                  <p className="text-sm text-gray-400">Check back after the first session is completed.</p>
                )}
              </div>
            )
          )}

          {/* Metadata footer */}
          {storyline?.generated_at && !editing && (
            <p className="mt-8 text-xs text-gray-400 dark:text-gray-600">
              Last updated {new Date(storyline.generated_at).toLocaleString()}
            </p>
          )}

          {/* Bot entry proposals (GM only) */}
          {isGm && proposals.length > 0 && (
            <div className="mt-10 rounded-xl border border-amber-700 bg-amber-950/30 p-5 space-y-4">
              <div>
                <h2 className="font-semibold text-amber-300">
                  Entry Proposals
                  <span className="ml-2 rounded-full bg-amber-600 px-2 py-0.5 text-xs text-white">
                    {proposals.length}
                  </span>
                </h2>
                <p className="text-xs text-amber-500 mt-1">
                  AI-suggested entries from session summaries. Approve to add to the wiki, or discard to remove.
                </p>
              </div>
              <div className="space-y-3">
                {proposals.map((p) => (
                  <div key={p.id} className="rounded-lg border border-amber-800 bg-gray-900 p-4">
                    {editingProposalId === p.id ? (
                      <ProposalEditForm
                        form={proposalEditForm}
                        onChange={setProposalEditForm}
                        onSubmit={handleSaveProposalEdit}
                        onCancel={() => setEditingProposalId(null)}
                        error={proposalEditError}
                        saving={savingProposal}
                      />
                    ) : (
                      <>
                        <div className="flex items-center gap-2 mb-2 flex-wrap">
                          <TypeBadge type={p.entry_type} />
                          {p.proposed_for_entry_id && (
                            <span className="inline-block rounded border border-sky-800 bg-sky-950 px-2 py-0.5 text-xs font-medium text-sky-300">
                              Update
                            </span>
                          )}
                          <span className="font-medium text-sm">{p.title}</span>
                          {p.pronouns && <span className="text-xs text-gray-500">({p.pronouns})</span>}
                        </div>
                        <p className="text-sm text-gray-300 whitespace-pre-wrap mb-3">{p.body}</p>
                        <div className="flex gap-3 flex-wrap">
                          <button onClick={() => handleApproveProposal(p)} className="rounded-lg bg-emerald-700 hover:bg-emerald-600 px-3 py-1.5 text-xs font-medium transition">Approve</button>
                          <button onClick={() => startEditProposal(p)} className="rounded-lg border border-indigo-800 text-indigo-400 hover:bg-indigo-950/40 px-3 py-1.5 text-xs font-medium transition">Edit</button>
                          <button onClick={() => handleDiscardProposal(p.id)} className="rounded-lg border border-red-800 text-red-400 hover:bg-red-950 px-3 py-1.5 text-xs font-medium transition">Discard</button>
                        </div>
                      </>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Relationship proposals (GM only) */}
          {isGm && relProposals.length > 0 && (
            <div className="mt-6 rounded-xl border border-violet-700 bg-violet-950/20 p-5 space-y-4">
              <div>
                <h2 className="font-semibold text-violet-300">
                  Relationship Proposals
                  <span className="ml-2 rounded-full bg-violet-600 px-2 py-0.5 text-xs text-white">
                    {relProposals.length}
                  </span>
                </h2>
                <p className="text-xs text-violet-400 mt-1">
                  AI-suggested connections between wiki entries. Approve to add, or discard.
                </p>
              </div>
              <div className="space-y-2">
                {relProposals.map((r) => {
                  const fromEntry = entryById[r.from_entry_id];
                  const toEntry = entryById[r.to_entry_id];
                  return (
                    <div key={r.id} className="rounded-lg border border-violet-800 bg-gray-900 px-4 py-3 flex items-center gap-3 flex-wrap">
                      <span className="font-medium text-sm text-gray-200">{fromEntry?.title ?? r.from_entry_id}</span>
                      <span className="rounded-full border border-violet-700 bg-violet-950 px-2 py-0.5 text-xs text-violet-300">{r.relation_label}</span>
                      <span className="font-medium text-sm text-gray-200">{toEntry?.title ?? r.to_entry_id}</span>
                      {r.inverse_label && (
                        <span className="text-xs text-gray-500">(reverse: {r.inverse_label})</span>
                      )}
                      <div className="ml-auto flex gap-2 shrink-0">
                        <button onClick={() => handleApproveRelProposal(r)} className="rounded-lg bg-emerald-700 hover:bg-emerald-600 px-2.5 py-1 text-xs font-medium transition">Approve</button>
                        <button onClick={() => handleDiscardRelProposal(r.id)} className="rounded-lg border border-red-800 text-red-400 hover:bg-red-950 px-2.5 py-1 text-xs font-medium transition">Discard</button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
