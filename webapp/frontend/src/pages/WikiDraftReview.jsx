/**
 * WikiDraftReview — GM review surface for an in-progress LLM draft.
 *
 * The GM lands here after pressing "Rephrase" on an article or after
 * approving a bot proposal that targets an existing entry. The LLM call
 * runs as a Celery task; this page polls until the draft is ready, then
 * lets the GM compare against the existing body, edit inline, send the
 * draft back to the LLM with feedback, approve, or discard.
 *
 * URL: /campaigns/:id/wiki/:entryId/draft
 */

import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useAuth } from "../hooks/useAuth.jsx";
import NavBar from "../components/NavBar.jsx";
import {
  fetchCampaign,
  fetchMembers,
  fetchLoreEntry,
  fetchLoreEntries,
  fetchLoreDraft,
  patchLoreDraft,
  iterateLoreDraft,
  approveLoreDraft,
  discardLoreDraft,
} from "../api/campaigns.js";
import { BodyWithLinks } from "./WikiArticle.jsx";

const POLL_INTERVAL_MS = 2000;
const AUTOSAVE_DEBOUNCE_MS = 1000;

export default function WikiDraftReview() {
  const { id: campaignId, entryId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();

  const [campaign, setCampaign] = useState(null);
  const [article, setArticle] = useState(null);
  const [allEntries, setAllEntries] = useState([]);
  const [members, setMembers] = useState([]);
  const [draft, setDraft] = useState(null);
  const [editedBody, setEditedBody] = useState("");
  const [editedTitle, setEditedTitle] = useState("");
  const [editedPronouns, setEditedPronouns] = useState("");
  const [comments, setComments] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [saving, setSaving] = useState(false);
  const [saveState, setSaveState] = useState("idle"); // idle | saving | saved | dirty
  const [submitting, setSubmitting] = useState(false);

  const lastSyncedRef = useRef({ body: "", title: "", pronouns: "" });

  // ── Initial load ───────────────────────────────────────────────────────────
  useEffect(() => {
    setLoading(true);
    setError(null);
    Promise.all([
      fetchCampaign(campaignId),
      fetchLoreEntry(campaignId, entryId),
      fetchLoreEntries(campaignId),
      fetchMembers(campaignId),
      fetchLoreDraft(campaignId, entryId).catch((e) => {
        if (/no draft/i.test(e.message) || /not found/i.test(e.message)) return null;
        throw e;
      }),
    ])
      .then(([c, art, entries, m, d]) => {
        setCampaign(c);
        setArticle(art);
        setAllEntries(entries);
        setMembers(m);
        if (d) {
          setDraft(d);
          setEditedBody(d.current_body ?? "");
          setEditedTitle(d.current_title ?? "");
          setEditedPronouns(d.current_pronouns ?? "");
          lastSyncedRef.current = {
            body: d.current_body ?? "",
            title: d.current_title ?? "",
            pronouns: d.current_pronouns ?? "",
          };
        }
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [campaignId, entryId]);

  const isGm = members.some((m) => m.user_id === user?.id && m.role === "gm");

  // ── Poll while generating ──────────────────────────────────────────────────
  useEffect(() => {
    if (!draft || draft.status !== "generating") return;
    const id = setInterval(async () => {
      try {
        const fresh = await fetchLoreDraft(campaignId, entryId);
        setDraft(fresh);
        if (fresh.status !== "generating") {
          // LLM just finished — reset editor to the new body unless GM has typed.
          const local = lastSyncedRef.current;
          if (
            local.body === editedBody &&
            local.title === editedTitle &&
            local.pronouns === editedPronouns
          ) {
            setEditedBody(fresh.current_body ?? "");
            setEditedTitle(fresh.current_title ?? "");
            setEditedPronouns(fresh.current_pronouns ?? "");
            lastSyncedRef.current = {
              body: fresh.current_body ?? "",
              title: fresh.current_title ?? "",
              pronouns: fresh.current_pronouns ?? "",
            };
          }
        }
      } catch (e) {
        // Likely 404 if draft was discarded elsewhere — bail to article view.
        if (/not found/i.test(e.message)) {
          navigate(`/campaigns/${campaignId}/wiki/${entryId}`);
        }
      }
    }, POLL_INTERVAL_MS);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft?.status, campaignId, entryId]);

  // ── Debounced autosave of GM inline edits ──────────────────────────────────
  useEffect(() => {
    if (!draft || draft.status !== "ready") return;
    const local = lastSyncedRef.current;
    const dirty =
      editedBody !== local.body ||
      editedTitle !== local.title ||
      editedPronouns !== local.pronouns;
    if (!dirty) {
      setSaveState((s) => (s === "saving" ? s : "idle"));
      return;
    }
    setSaveState("dirty");
    const timer = setTimeout(async () => {
      try {
        setSaving(true);
        setSaveState("saving");
        const updated = await patchLoreDraft(campaignId, entryId, draft.id, {
          current_body: editedBody,
          current_title: editedTitle,
          current_pronouns: editedPronouns || null,
        });
        setDraft(updated);
        lastSyncedRef.current = {
          body: updated.current_body ?? "",
          title: updated.current_title ?? "",
          pronouns: updated.current_pronouns ?? "",
        };
        setSaveState("saved");
      } catch (e) {
        setActionError(`Autosave failed: ${e.message}`);
        setSaveState("dirty");
      } finally {
        setSaving(false);
      }
    }, AUTOSAVE_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [editedBody, editedTitle, editedPronouns, draft, campaignId, entryId]);

  // ── Handlers ───────────────────────────────────────────────────────────────
  async function handleApprove() {
    if (!draft || saving || submitting) return;
    setSubmitting(true);
    setActionError(null);
    try {
      // Flush any pending edits first so approve picks up the latest body.
      const local = lastSyncedRef.current;
      if (
        editedBody !== local.body ||
        editedTitle !== local.title ||
        editedPronouns !== local.pronouns
      ) {
        await patchLoreDraft(campaignId, entryId, draft.id, {
          current_body: editedBody,
          current_title: editedTitle,
          current_pronouns: editedPronouns || null,
        });
      }
      await approveLoreDraft(campaignId, entryId, draft.id);
      navigate(`/campaigns/${campaignId}/wiki/${entryId}`);
    } catch (e) {
      setActionError(`Approve failed: ${e.message}`);
      setSubmitting(false);
    }
  }

  async function handleIterate() {
    if (!draft || !comments.trim() || submitting) return;
    setSubmitting(true);
    setActionError(null);
    try {
      // Flush edits so the LLM sees the latest body when iterating.
      const local = lastSyncedRef.current;
      if (
        editedBody !== local.body ||
        editedTitle !== local.title ||
        editedPronouns !== local.pronouns
      ) {
        await patchLoreDraft(campaignId, entryId, draft.id, {
          current_body: editedBody,
          current_title: editedTitle,
          current_pronouns: editedPronouns || null,
        });
      }
      const updated = await iterateLoreDraft(
        campaignId,
        entryId,
        draft.id,
        comments.trim(),
      );
      setDraft(updated);
      setComments("");
    } catch (e) {
      setActionError(`Send to LLM failed: ${e.message}`);
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDiscard() {
    if (!draft || submitting) return;
    if (!confirm("Discard this draft? Any unsaved edits will be lost.")) return;
    setSubmitting(true);
    setActionError(null);
    try {
      await discardLoreDraft(campaignId, entryId, draft.id);
      navigate(`/campaigns/${campaignId}/wiki/${entryId}`);
    } catch (e) {
      setActionError(`Discard failed: ${e.message}`);
      setSubmitting(false);
    }
  }

  // ── Rendering ──────────────────────────────────────────────────────────────
  if (loading) {
    return <PageShell><div className="p-8 text-sm text-gray-500">Loading…</div></PageShell>;
  }
  if (error) {
    return <PageShell><div className="p-8 text-sm text-red-400">{error}</div></PageShell>;
  }
  if (!isGm) {
    return (
      <PageShell>
        <div className="p-8 text-sm text-red-400">Only the GM can review wiki drafts.</div>
      </PageShell>
    );
  }
  if (!draft) {
    return (
      <PageShell>
        <div className="p-8">
          <p className="text-sm text-gray-400">No draft is in progress for this article.</p>
          <Link
            to={`/campaigns/${campaignId}/wiki/${entryId}`}
            className="mt-3 inline-block text-sm text-indigo-400 hover:underline"
          >
            ← Back to article
          </Link>
        </div>
      </PageShell>
    );
  }

  const entryByTitle = Object.fromEntries(allEntries.map((e) => [e.title, e]));
  const isGenerating = draft.status === "generating";
  const isReady = draft.status === "ready";
  const isFailed = draft.status === "failed";
  const isMerge = !!draft.source_proposal_id;

  return (
    <PageShell>
      <header className="border-b border-gray-200 dark:border-gray-800 px-4 py-3 flex items-center gap-4">
        <Link
          to={`/campaigns/${campaignId}/wiki/${entryId}`}
          className="text-sm text-gray-500 hover:text-gray-900 dark:hover:text-white transition"
        >
          ← Back to article
        </Link>
        <div className="ml-auto"><NavBar /></div>
      </header>

      <div className="px-6 py-6 max-w-7xl mx-auto">
        <div className="mb-6">
          <p className="text-xs font-semibold uppercase tracking-wide text-gray-500">
            {isMerge ? "Merging proposal into" : "LLM rephrase of"}
          </p>
          <h1 className="mt-1 text-2xl font-bold">{article?.entry?.title}</h1>
          <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">
            Review the draft below. You can edit it directly, send it back to the LLM with
            comments, or approve it to replace the article (the previous version is saved
            in the article's edit history).
          </p>
        </div>

        <DraftStatusBanner
          status={draft.status}
          iteration={draft.iteration_count}
          error={draft.last_error}
        />

        {actionError && (
          <div className="mb-4 rounded border border-red-700 bg-red-950 px-3 py-2 text-sm text-red-200">
            {actionError}
          </div>
        )}

        <div className="grid gap-6 lg:grid-cols-2">
          {/* Existing version (read-only) */}
          <section className="space-y-3">
            <h2 className="text-sm font-semibold uppercase tracking-wide text-gray-500">
              Current article
            </h2>
            <div className="rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-50 dark:bg-gray-900/40 p-4 max-h-[70vh] overflow-y-auto">
              <BodyWithLinks
                body={article?.entry?.body ?? ""}
                entryByTitle={entryByTitle}
                campaignId={campaignId}
              />
            </div>
          </section>

          {/* Proposed draft (editable when ready) */}
          <section className="space-y-3">
            <div className="flex items-baseline justify-between">
              <h2 className="text-sm font-semibold uppercase tracking-wide text-gray-500">
                Proposed draft
              </h2>
              <SaveIndicator state={saveState} />
            </div>

            {isGenerating && (
              <div className="rounded-lg border border-amber-700 bg-amber-950 px-4 py-6 text-sm text-amber-200">
                <p className="font-medium">The LLM is working on this draft.</p>
                <p className="mt-1 text-amber-300/80">
                  This page will refresh automatically when it is ready (usually under 30 seconds).
                </p>
              </div>
            )}

            {(isReady || isFailed) && (
              <div className="space-y-3">
                <div className="grid gap-2">
                  <label className="text-xs font-medium text-gray-500">Title</label>
                  <input
                    type="text"
                    value={editedTitle}
                    onChange={(e) => setEditedTitle(e.target.value)}
                    disabled={isFailed}
                    className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-3 py-2 text-sm disabled:opacity-50"
                  />
                </div>
                <div className="grid gap-2">
                  <label className="text-xs font-medium text-gray-500">Pronouns (optional)</label>
                  <input
                    type="text"
                    value={editedPronouns}
                    onChange={(e) => setEditedPronouns(e.target.value)}
                    disabled={isFailed}
                    className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-3 py-2 text-sm disabled:opacity-50"
                  />
                </div>
                <div className="grid gap-2">
                  <label className="text-xs font-medium text-gray-500">Body</label>
                  <textarea
                    value={editedBody}
                    onChange={(e) => setEditedBody(e.target.value)}
                    disabled={isFailed}
                    rows={20}
                    className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-3 py-2 text-sm font-mono disabled:opacity-50"
                  />
                  <p className="text-xs text-gray-500">
                    Markdown is rendered as in the article view. Wiki links use{" "}
                    <code>[[Title]]</code> or <code>[[Title|Display]]</code>.
                  </p>
                </div>
              </div>
            )}
          </section>
        </div>

        {/* Iteration form */}
        {isReady && (
          <section className="mt-8 rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 p-4">
            <h2 className="text-sm font-semibold uppercase tracking-wide text-gray-500 mb-2">
              Send back to the LLM
            </h2>
            <p className="text-xs text-gray-500 mb-3">
              Optional. Describe what you want changed, then press <strong>Send to LLM</strong>.
              Your inline edits above are saved and forwarded as the working draft.
            </p>
            <textarea
              value={comments}
              onChange={(e) => setComments(e.target.value)}
              placeholder="e.g. Tighten the second paragraph, expand the temple section, replace the phrase 'really really' with something better."
              rows={4}
              className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-3 py-2 text-sm"
            />
            <div className="mt-2 flex justify-end">
              <button
                onClick={handleIterate}
                disabled={!comments.trim() || submitting}
                className="rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 disabled:cursor-not-allowed px-4 py-2 text-sm font-medium text-white transition"
              >
                {submitting ? "Sending…" : "Send to LLM"}
              </button>
            </div>
          </section>
        )}

        {/* Final actions */}
        <div className="mt-8 flex items-center justify-between gap-3 border-t border-gray-200 dark:border-gray-800 pt-4">
          <button
            onClick={handleDiscard}
            disabled={submitting}
            className="rounded-lg border border-red-800 text-red-400 hover:bg-red-950 disabled:opacity-50 px-4 py-2 text-sm transition"
          >
            Discard draft
          </button>
          <div className="flex items-center gap-3">
            <Link
              to={`/campaigns/${campaignId}/wiki/${entryId}`}
              className="text-sm text-gray-500 hover:text-gray-900 dark:hover:text-white transition"
            >
              Cancel
            </Link>
            <button
              onClick={handleApprove}
              disabled={!isReady || submitting || saving}
              className="rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 disabled:cursor-not-allowed px-4 py-2 text-sm font-medium text-white transition"
            >
              {submitting ? "Approving…" : "Approve and replace article"}
            </button>
          </div>
        </div>
      </div>
    </PageShell>
  );
}

function PageShell({ children }) {
  return <div className="min-h-screen bg-white dark:bg-gray-950 text-gray-900 dark:text-gray-100">{children}</div>;
}

function DraftStatusBanner({ status, iteration, error }) {
  if (status === "generating") {
    return (
      <div className="mb-6 rounded-lg border border-amber-700 bg-amber-950/60 px-4 py-3 text-sm text-amber-200">
        <span className="font-medium">Generating draft…</span>{" "}
        {iteration > 0
          ? `iteration ${iteration} (the LLM is reworking the draft based on your last comment).`
          : "the LLM is producing the first draft."}
      </div>
    );
  }
  if (status === "failed") {
    return (
      <div className="mb-6 rounded-lg border border-red-700 bg-red-950 px-4 py-3 text-sm text-red-200">
        <p className="font-medium">The LLM failed to produce a draft.</p>
        {error && <p className="mt-1 font-mono text-xs text-red-300/80">{error}</p>}
        <p className="mt-2">
          You can edit the draft body manually below and approve it as a normal edit, send the
          current body back to the LLM with new instructions, or discard the draft.
        </p>
      </div>
    );
  }
  if (iteration > 0) {
    return (
      <div className="mb-6 rounded-lg border border-emerald-800 bg-emerald-950/60 px-4 py-3 text-sm text-emerald-200">
        Draft is ready (iteration {iteration}).
      </div>
    );
  }
  return null;
}

function SaveIndicator({ state }) {
  if (state === "saving") return <span className="text-xs text-gray-500">Saving…</span>;
  if (state === "saved") return <span className="text-xs text-emerald-500">Saved</span>;
  if (state === "dirty") return <span className="text-xs text-amber-500">Unsaved edits</span>;
  return null;
}
