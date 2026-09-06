/**
 * WikiProposals — the GM's queue of suggested wiki updates (#379).
 *
 * Entries and relationships the backend proposed from a session summary. It
 * used to be called "AI Proposals" here, "Entry Proposals" one heading down,
 * "Bot Proposals" on the campaign page and "lore proposals" on the session —
 * and "Bot" was wrong on top of that, since the Celery worker writes these, not
 * the Discord bot. The route keeps `/wiki/proposals`; only the words change.
 *
 * URL: /campaigns/:id/wiki/proposals
 */

import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";
import BlockedState from "../components/BlockedState.jsx";
import { SUGGESTED_WIKI_UPDATES, WIKI } from "../vocabulary.js";
import {
  fetchCampaign,
  fetchMembers,
  fetchLoreEntries,
  fetchLoreProposals,
  updateLoreEntry,
  deleteLoreEntry,
  approveLoreEntry,
  startLoreDraft,
  fetchRelationshipProposals,
  deleteRelationship,
  approveRelationship,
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

export default function WikiProposals() {
  const { id: campaignId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();

  const [campaign, setCampaign] = useState(null);
  const [members, setMembers] = useState([]);
  const [allEntries, setAllEntries] = useState([]);
  const [proposals, setProposals] = useState([]);
  const [relProposals, setRelProposals] = useState([]);
  // Which campaign the queue in hand belongs to. "Loading" is that comparison
  // rather than a flag the fetch effect has to raise before it starts (#182).
  const [loadedFor, setLoadedFor] = useState(null);
  const loading = loadedFor !== campaignId;
  const [error, setError] = useState(null);

  const [editingProposalId, setEditingProposalId] = useState(null);
  const [proposalEditForm, setProposalEditForm] = useState({ entry_type: "npc", title: "", pronouns: "", body: "" });
  const [proposalEditError, setProposalEditError] = useState(null);
  const [savingProposal, setSavingProposal] = useState(false);

  // #385 — one action may be in flight at a time, its failure is reported on
  // the row that failed, and a direct approve leaves a receipt behind instead
  // of just making the row disappear.
  const [busy, setBusy] = useState(null);           // { id, action } in flight
  const [rowErrors, setRowErrors] = useState({});   // { [id]: message }
  const [approvedNotice, setApprovedNotice] = useState(null); // { id, title }

  const setRowError = (id, message) =>
    setRowErrors((prev) => ({ ...prev, [id]: message }));
  const isBusy = (id, action) => busy?.id === id && busy.action === action;

  useEffect(() => {
    Promise.all([
      fetchCampaign(campaignId),
      fetchMembers(campaignId),
      fetchLoreEntries(campaignId),
      fetchLoreProposals(campaignId),
      fetchRelationshipProposals(campaignId),
    ])
      .then(([c, m, entries, props, rels]) => {
        setCampaign(c);
        setMembers(m);
        setAllEntries(entries);
        setProposals(props);
        setRelProposals(rels);
        setError(null);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoadedFor(campaignId));
  }, [campaignId]);

  const isGm = members.some((m) => m.user_id === user?.id && m.role === "gm");
  const entryById = Object.fromEntries(allEntries.map((e) => [e.id, e]));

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

  /**
   * Run one queue action, with the busy/error handling all four of them used
   * to lack (#385): a second click while the first is in flight is dropped
   * rather than firing the request twice, and a failure lands beside the row
   * that failed instead of in a native `alert()` — the only one in the product.
   */
  async function runRowAction(id, action, fn) {
    if (busy) return;
    setBusy({ id, action });
    setRowError(id, null);
    try {
      await fn();
    } catch (err) {
      setRowError(id, err.message);
    } finally {
      setBusy(null);
    }
  }

  // A new-entry suggestion: there is nothing to merge into, so approving it
  // writes the article as shown. The row vanishing was the only feedback the
  // GM got; now the article it became is one click away.
  function handleApproveProposal(proposal) {
    return runRowAction(proposal.id, "approve", async () => {
      const approved = await approveLoreEntry(campaignId, proposal.id);
      setProposals((prev) => prev.filter((p) => p.id !== proposal.id));
      setAllEntries((prev) => {
        const without = prev.filter((e) => e.id !== approved.id);
        return [...without, approved].sort((a, b) => a.title.localeCompare(b.title));
      });
      setApprovedNotice({ id: approved.id, title: approved.title });
    });
  }

  // A suggestion that targets an existing article goes through the draft
  // pipeline, so the GM reviews the LLM's merge before it lands. That is a
  // different destination from "Approve", and it now has a different button:
  // the old shared one gave no warning that clicking it would leave this page.
  function handleReviewMerge(proposal) {
    return runRowAction(proposal.id, "merge", async () => {
      await startLoreDraft(campaignId, proposal.proposed_for_entry_id, {
        sourceProposalId: proposal.id,
      });
      navigate(`/campaigns/${campaignId}/wiki/${proposal.proposed_for_entry_id}/draft`);
    });
  }

  function handleDiscardProposal(id) {
    if (!confirm("Discard this suggestion? This cannot be undone.")) return undefined;
    return runRowAction(id, "discard", async () => {
      await deleteLoreEntry(campaignId, id);
      setProposals((prev) => prev.filter((p) => p.id !== id));
    });
  }

  function handleApproveRelProposal(rel) {
    return runRowAction(rel.id, "approve", async () => {
      await approveRelationship(campaignId, rel.id);
      setRelProposals((prev) => prev.filter((r) => r.id !== rel.id));
    });
  }

  function handleDiscardRelProposal(id) {
    if (!confirm("Discard this suggested relationship?")) return undefined;
    return runRowAction(id, "discard", async () => {
      await deleteRelationship(campaignId, id);
      setRelProposals((prev) => prev.filter((r) => r.id !== id));
    });
  }

  if (loading) {
    return (
      <div className="min-h-screen bg-white dark:bg-gray-950 flex items-center justify-center">
        <p className="text-gray-500">Loading…</p>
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

  if (!isGm) {
    return (
      <BlockedState
        message="Suggested wiki updates are reviewed by the GM."
        detail="They are drafts of what the campaign wiki might say next, so they wait for the GM's approval before anyone reads them. The wiki itself is open to you."
        links={[
          { to: `/campaigns/${campaignId}/wiki`, label: "Back to the wiki" },
          { to: `/campaigns/${campaignId}`, label: "Back to the campaign" },
          { to: "/dashboard", label: "Back to dashboard" },
        ]}
      />
    );
  }

  const totalCount = proposals.length + relProposals.length;

  return (
    <div className="bg-white dark:bg-gray-950 text-gray-900 dark:text-white">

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
          <Link
            to={`/campaigns/${campaignId}/wiki`}
            className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition"
          >
            {WIKI}
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <span className="font-semibold">{SUGGESTED_WIKI_UPDATES}</span>
        </div>
      </header>

      <main className="max-w-3xl mx-auto px-6 py-8">
        <div className="mb-6">
          <h1 className="text-2xl font-bold">
            {SUGGESTED_WIKI_UPDATES}
            {totalCount > 0 && (
              <span className="ml-3 rounded-full bg-amber-600 px-2.5 py-0.5 text-sm text-white font-normal">
                {totalCount}
              </span>
            )}
          </h1>
          <p className="text-sm text-gray-500 mt-1">
            Articles and connections the app drafted from your session summaries. Review, edit,
            then approve or discard. A suggestion marked <span className="text-sky-400">Update</span>{" "}
            changes an article you already have, so it goes through a merge review first.
          </p>
        </div>

        {/* A direct approve used to be indistinguishable from a click that did
            nothing: the row disappeared and that was all (#385). */}
        {approvedNotice && (
          <div className="mb-6 flex flex-wrap items-center gap-3 rounded-lg border border-emerald-800 bg-emerald-950/40 px-4 py-2.5 text-sm text-emerald-300">
            <span>Added &ldquo;{approvedNotice.title}&rdquo; to the wiki.</span>
            <Link
              to={`/campaigns/${campaignId}/wiki/${approvedNotice.id}`}
              className="underline hover:text-emerald-200"
            >
              View article
            </Link>
          </div>
        )}

        {totalCount === 0 && (
          <div className="rounded-xl border border-dashed border-gray-300 dark:border-gray-700 px-8 py-12 text-center">
            <p className="text-gray-500">Nothing suggested right now.</p>
            <p className="text-sm text-gray-400 mt-1">
              New suggestions appear here automatically after a session summary is processed.
            </p>
          </div>
        )}

        {/* Suggested articles */}
        {proposals.length > 0 && (
          <section className="mb-8">
            <h2 className="text-sm font-semibold text-amber-400 uppercase tracking-wider mb-3">
              Suggested articles
              <span className="ml-2 rounded-full bg-amber-600/80 px-2 py-0.5 text-xs text-white normal-case tracking-normal">
                {proposals.length}
              </span>
            </h2>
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
                      {/* "Appended" was never what happened: the LLM merges
                          the suggestion into the whole article and the GM
                          reviews the result, which is what the draft page then
                          asks them to approve (#385). */}
                      {p.proposed_for_entry_id && entryById[p.proposed_for_entry_id] && (
                        <p className="text-xs text-sky-400 mb-2">
                          Will be merged into{" "}
                          <Link
                            to={`/campaigns/${campaignId}/wiki/${p.proposed_for_entry_id}`}
                            className="underline hover:text-sky-300"
                          >
                            {entryById[p.proposed_for_entry_id].title}
                          </Link>
                          , for you to review before it replaces the article
                        </p>
                      )}
                      <p className="text-sm text-gray-300 whitespace-pre-wrap mb-3">{p.body}</p>
                      <div className="flex gap-3 flex-wrap">
                        {p.proposed_for_entry_id ? (
                          <button
                            onClick={() => handleReviewMerge(p)}
                            disabled={busy !== null}
                            className="rounded-lg bg-sky-700 hover:bg-sky-600 disabled:opacity-50 disabled:cursor-not-allowed px-3 py-1.5 text-xs font-medium transition"
                          >
                            {isBusy(p.id, "merge") ? "Preparing merge…" : "Review merge…"}
                          </button>
                        ) : (
                          <button
                            onClick={() => handleApproveProposal(p)}
                            disabled={busy !== null}
                            className="rounded-lg bg-emerald-700 hover:bg-emerald-600 disabled:opacity-50 disabled:cursor-not-allowed px-3 py-1.5 text-xs font-medium transition"
                          >
                            {isBusy(p.id, "approve") ? "Approving…" : "Approve"}
                          </button>
                        )}
                        <button
                          onClick={() => startEditProposal(p)}
                          disabled={busy !== null}
                          className="rounded-lg border border-indigo-800 text-indigo-400 hover:bg-indigo-950/40 disabled:opacity-50 disabled:cursor-not-allowed px-3 py-1.5 text-xs font-medium transition"
                        >
                          Edit
                        </button>
                        <button
                          onClick={() => handleDiscardProposal(p.id)}
                          disabled={busy !== null}
                          className="rounded-lg border border-red-800 text-red-400 hover:bg-red-950 disabled:opacity-50 disabled:cursor-not-allowed px-3 py-1.5 text-xs font-medium transition"
                        >
                          {isBusy(p.id, "discard") ? "Discarding…" : "Discard"}
                        </button>
                      </div>
                      {rowErrors[p.id] && (
                        <p className="mt-2 text-xs text-red-400">{rowErrors[p.id]}</p>
                      )}
                    </>
                  )}
                </div>
              ))}
            </div>
          </section>
        )}

        {/* Suggested relationships */}
        {relProposals.length > 0 && (
          <section>
            <h2 className="text-sm font-semibold text-violet-400 uppercase tracking-wider mb-3">
              Suggested relationships
              <span className="ml-2 rounded-full bg-violet-600/80 px-2 py-0.5 text-xs text-white normal-case tracking-normal">
                {relProposals.length}
              </span>
            </h2>
            <div className="space-y-2">
              {relProposals.map((r) => {
                const fromEntry = entryById[r.from_entry_id];
                const toEntry = entryById[r.to_entry_id];
                return (
                  <div key={r.id} className="rounded-lg border border-violet-800 bg-gray-900 px-4 py-3">
                    <div className="flex items-center gap-3 flex-wrap">
                      <span className="font-medium text-sm text-gray-200">{fromEntry?.title ?? r.from_entry_id}</span>
                      <span className="rounded-full border border-violet-700 bg-violet-950 px-2 py-0.5 text-xs text-violet-300">{r.relation_label}</span>
                      <span className="font-medium text-sm text-gray-200">{toEntry?.title ?? r.to_entry_id}</span>
                      {r.inverse_label && (
                        <span className="text-xs text-gray-500">(reverse: {r.inverse_label})</span>
                      )}
                      <div className="ml-auto flex gap-2 shrink-0">
                        <button
                          onClick={() => handleApproveRelProposal(r)}
                          disabled={busy !== null}
                          className="rounded-lg bg-emerald-700 hover:bg-emerald-600 disabled:opacity-50 disabled:cursor-not-allowed px-2.5 py-1 text-xs font-medium transition"
                        >
                          {isBusy(r.id, "approve") ? "Approving…" : "Approve"}
                        </button>
                        <button
                          onClick={() => handleDiscardRelProposal(r.id)}
                          disabled={busy !== null}
                          className="rounded-lg border border-red-800 text-red-400 hover:bg-red-950 disabled:opacity-50 disabled:cursor-not-allowed px-2.5 py-1 text-xs font-medium transition"
                        >
                          {isBusy(r.id, "discard") ? "Discarding…" : "Discard"}
                        </button>
                      </div>
                    </div>
                    {rowErrors[r.id] && (
                      <p className="mt-2 text-xs text-red-400">{rowErrors[r.id]}</p>
                    )}
                  </div>
                );
              })}
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
