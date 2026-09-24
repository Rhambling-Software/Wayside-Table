/**
 * WikiFront — the wiki's front page, whose body is the living campaign
 * narrative.
 *
 * To a GM this page is called **Wiki**, nothing else (#379): it used to be
 * "Wiki" in every breadcrumb and "Campaign Story" in its own heading, which
 * read as two different places.
 *
 * It used to be called `CampaignStoryline.jsx`, on the grounds that the
 * storyline is what it renders. D47 took the storyline off it — the story and
 * the timeline are a page of their own now (`CampaignStoryline.jsx`, lane 3,
 * CAMP-6) — so what is left here is the wiki landing, its category tree, its
 * search and the GM's suggestions row, which is what lane 8 replaces
 * (WIKI-1, WIKI-2, WIKI-10; build plan §4). The name now says which of the two
 * this is. Nothing in it changed with the move.
 *
 * Layout mirrors WikiArticle: left category sidebar, main prose area.
 *
 * URL: /campaigns/:id/wiki  (the default wiki landing)
 */

import { useEffect, useState, useCallback } from "react";
import { Link, useParams } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";
import { SUGGESTED_WIKI_UPDATES, WIKI, WIKI_HOME } from "../vocabulary.js";
import {
  ENTRY_TYPES as LORE_TYPES,
  ENTRY_TYPE_LABELS as TYPE_LABELS,
} from "../entryTypes.js";
import {
  fetchCampaign,
  fetchMembers,
  fetchLoreEntriesPage,
  fetchStoryline,
  updateStoryline,
  regenerateStoryline,
  appendStorylineChapter,
  fetchLoreProposals,
  fetchRelationshipProposals,
} from "../api/campaigns.js";
import { fetchSessions } from "../api/sessions.js";
import WikiSearch from "../components/WikiSearch.jsx";

// ── Constants (shared with WikiArticle) ───────────────────────────────────────

/**
 * Shown when the suggestions read fails, so "we could not ask" never renders
 * as "there is nothing" (#375). The same sentence appears on CampaignDetail.
 */
const PROPOSALS_ERROR = "Couldn't load suggested wiki updates.";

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

// ── Main page ─────────────────────────────────────────────────────────────────

export default function WikiFront() {
  const { id: campaignId } = useParams();
  const { user } = useAuth();

  const [campaign, setCampaign] = useState(null);
  const [members, setMembers] = useState([]);
  const [allEntries, setAllEntries] = useState([]);
  const [entriesTotal, setEntriesTotal] = useState(0);
  const [loadingMoreEntries, setLoadingMoreEntries] = useState(false);
  // #395 — a failed "Load more" used to go through the page-level `setError`,
  // which replaces the whole storyline with one red line. The story is fine;
  // the next page of the category list is what failed.
  const [loadMoreError, setLoadMoreError] = useState(null);
  const [sessions, setSessions] = useState([]);
  const [storyline, setStoryline] = useState(null); // null = not found yet
  // Which campaign the page in hand was built from. "Loading" is that
  // comparison rather than a flag the fetch effect raises before it starts,
  // which is what let it be raised from inside an effect at all (#182).
  const [loadedFor, setLoadedFor] = useState(null);
  const loading = loadedFor !== campaignId;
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
  // An empty queue and a queue we could not read are different facts, and this
  // used to render both as "no badge" (#375). A GM who cannot see the count
  // should at least be told the count is missing.
  const [proposalsError, setProposalsError] = useState(null);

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
      try { sessionStorage.setItem("wikiSidebarOpen", JSON.stringify([...next])); } catch { /* ignore: sessionStorage may be unavailable (e.g. private browsing quota) */ }
      return next;
    });
  }

  useEffect(() => {
    Promise.all([
      fetchCampaign(campaignId),
      fetchMembers(campaignId),
      fetchLoreEntriesPage(campaignId),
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
        setAllEntries(entries.items);
        setEntriesTotal(entries.total);
        setSessions(sess ?? []);
        setStoryline(sl);
        setError(null);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoadedFor(campaignId));
  }, [campaignId]);

  const isGm = members.some((m) => m.user_id === user?.id && m.role === "gm");

  useEffect(() => {
    if (!isGm) return;
    Promise.all([
      fetchLoreProposals(campaignId),
      fetchRelationshipProposals(campaignId),
    ])
      .then(([entryProposals, relationshipProposals]) => {
        setProposals(entryProposals ?? []);
        setRelProposals(relationshipProposals ?? []);
        // Cleared by the read that succeeded rather than by the one about to
        // start, so a re-read does not blank the badge on its way (#182).
        setProposalsError(null);
      })
      .catch(() => setProposalsError(PROPOSALS_ERROR));
  }, [campaignId, isGm]);

  // Entries and relationships are both "suggested wiki updates" (vocabulary.js),
  // so the badge counts both rather than only the half this page used to fetch.
  const proposalCount = proposals.length + relProposals.length;


  // Can only generate if there's at least one completed session with a summary.
  const hasGeneratableSessions = sessions.some(
    (s) => s.status === "completed" && s.has_summary
  );

  async function loadMoreEntries() {
    setLoadingMoreEntries(true);
    setLoadMoreError(null);
    try {
      const { items, total } = await fetchLoreEntriesPage(campaignId, {
        offset: allEntries.length,
      });
      setAllEntries((prev) => [...prev, ...items]);
      setEntriesTotal(total);
    } catch (e) {
      setLoadMoreError(`Couldn't load more articles: ${e.message}`);
    } finally {
      setLoadingMoreEntries(false);
    }
  }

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
        <p className="text-red-700 dark:text-red-400">{error}</p>
      </div>
    );
  }

  // ── Render ─────────────────────────────────────────────────────────────────

  return (
    <div className="flex flex-1 flex-col bg-white dark:bg-gray-950 text-gray-900 dark:text-white">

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
          <span className="font-semibold">{WIKI}</span>
        </div>
      </header>

      <div className="flex flex-1">

        {/* Left sidebar */}
        <aside className="hidden md:flex flex-col w-52 shrink-0 border-r border-gray-200 dark:border-gray-800 py-6 px-3 gap-1 overflow-y-auto">
          <p className="text-xs font-semibold text-gray-500 uppercase tracking-wider px-2 mb-2">{WIKI}</p>

          {/* The wiki front page — where we already are. */}
          <div className="w-full flex items-center justify-between rounded-lg px-2 py-1.5 text-sm font-semibold text-indigo-600 dark:text-indigo-400 bg-indigo-50 dark:bg-indigo-950/40 mb-1 cursor-default">
            <span>{WIKI_HOME}</span>
          </div>

          {/* GM wiki actions */}
          {isGm && (
            <>
              <Link
                to={`/campaigns/${campaignId}/wiki/new`}
                className="w-full flex items-center justify-between rounded-lg px-2 py-1.5 text-sm text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-white transition"
              >
                <span>New article</span>
                <span className="text-xs text-gray-500">+</span>
              </Link>
              <Link
                to={`/campaigns/${campaignId}/wiki/proposals`}
                className="w-full flex items-center justify-between rounded-lg px-2 py-1.5 text-sm text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-white transition"
              >
                <span>{SUGGESTED_WIKI_UPDATES}</span>
                {proposalCount > 0 && (
                  <span className="rounded-full bg-amber-700 px-1.5 py-0.5 text-xs text-white leading-none">
                    {proposalCount}
                  </span>
                )}
              </Link>
            </>
          )}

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
          {allEntries.length < entriesTotal && (
            <button
              type="button"
              onClick={loadMoreEntries}
              disabled={loadingMoreEntries}
              className="mt-2 w-full rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs text-gray-600 dark:text-gray-400 hover:border-indigo-600 hover:text-indigo-400 transition disabled:opacity-50"
            >
              {loadingMoreEntries ? "Loading…" : `Load more (${allEntries.length} of ${entriesTotal})`}
            </button>
          )}
          {loadMoreError && (
            <p className="mt-1 px-2 text-xs text-red-700 dark:text-red-400">{loadMoreError}</p>
          )}
        </aside>

        {/* Main content */}
        <main className="flex-1 min-w-0 px-6 py-8 max-w-4xl mx-auto">

          {/* Title + controls */}
          <div className="border-b border-gray-200 dark:border-gray-700 pb-4 mb-6 flex items-start justify-between gap-4 flex-wrap">
            <div>
              <h1 className="text-2xl font-bold">{WIKI}</h1>
            </div>

            {isGm && (
              <div className="flex flex-wrap gap-2 shrink-0">
                {!editing && (
                  <>
                    <Link
                      to={`/campaigns/${campaignId}/wiki/new`}
                      className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:bg-gray-100 dark:hover:bg-gray-800 transition"
                    >
                      New article
                    </Link>
                    {/* The only way into the suggestions queue used to be the
                        category rail, which is `hidden md:flex` — so on a phone
                        there was no route to it at all (#375). It lives beside
                        "New article" now, in the main column, which every
                        screen size renders. */}
                    <Link
                      to={`/campaigns/${campaignId}/wiki/proposals`}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-amber-700 text-amber-700 dark:text-amber-300 px-3 py-1.5 text-xs hover:bg-amber-50 dark:hover:bg-amber-950/30 transition"
                    >
                      {SUGGESTED_WIKI_UPDATES}
                      {proposalCount > 0 && (
                        <span className="rounded-full bg-amber-700 px-1.5 py-0.5 text-[10px] leading-none text-white">
                          {proposalCount}
                        </span>
                      )}
                    </Link>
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
                    {/* The one destructive action on this page, and the only
                        one that had no confirm — "Discard draft", "Discard
                        this suggestion" and "Restore to version" all ask
                        (#395). Appending a chapter only adds, so it does not. */}
                    <button
                      disabled={actionBusy || !hasGeneratableSessions}
                      title={!hasGeneratableSessions ? "No completed sessions with summaries yet" : undefined}
                      onClick={() => {
                        if (!confirm("Regenerate the whole story from scratch? The story as it stands now will be replaced.")) return;
                        doAction(() => regenerateStoryline(campaignId), "Full regeneration queued — refresh in a moment.");
                      }}
                      className="rounded-lg border border-red-300 dark:border-red-800 text-red-700 dark:text-red-400 px-3 py-1.5 text-xs hover:bg-red-50 dark:hover:bg-red-950/30 disabled:opacity-50 disabled:cursor-not-allowed transition"
                    >
                      {actionBusy ? "Working…" : "Full regenerate"}
                    </button>
                  </>
                )}
              </div>
            )}
          </div>

          {/* Search lives in the main column, not the rail, so it is reachable
              at every screen size and there is exactly one of it per page
              (#396). The article page puts its copy in the rail, which is that
              page's only navigation surface. */}
          <WikiSearch campaignId={campaignId} className="mb-6 max-w-md" />

          {/* The suggestions read failed — say so beside the link it belongs
              to, rather than leaving the badge silently absent (#375). */}
          {isGm && proposalsError && (
            <p className="mb-4 text-xs text-amber-700 dark:text-amber-400">{proposalsError}</p>
          )}

          {/* Action feedback */}
          {actionMsg && (
            <div className={`mb-4 rounded-lg px-4 py-2 text-sm ${actionMsg.type === "ok" ? "bg-green-50 text-green-800 dark:bg-green-950/30 dark:text-green-400" : "bg-red-50 text-red-800 dark:bg-red-950/30 dark:text-red-400"}`}>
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
              {saveError && <p className="text-xs text-red-700 dark:text-red-400">{saveError}</p>}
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
                  // A markdown thematic break (`---`, `***`, a run of em
                  // dashes) is not prose and not a heading — drop it rather
                  // than print a literal line of dashes (#773).
                  if (/^[-–—*_\s]{3,}$/.test(trimmed)) return null;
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
                <p className="text-gray-500 mb-2">No story yet.</p>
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

          {/* Metadata footer.

              gray-500/gray-400 rather than the gray-400/gray-600 the rest of
              the pre-redesign pages use for a faint line: at 12px that pair is
              #99a1af on white, 2.6:1, which is a WCAG 2.2 AA failure of 1.4.3.
              Found by J6's axe scan (#726) — the journeys are the first thing
              ever to draw this line in the e2e stack, because until they
              seeded a story there was no `generated_at` here to print. The
              same pair is on sixteen other faint lines across the pages lanes
              4, 5 and 8 have still to rebuild; this is the one a journey
              walks. */}
          {storyline?.generated_at && !editing && (
            <p className="mt-8 text-xs text-gray-500 dark:text-gray-400">
              Last updated {new Date(storyline.generated_at).toLocaleString()}
            </p>
          )}

        </main>
      </div>
    </div>
  );
}
