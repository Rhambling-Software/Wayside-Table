/**
 * Dashboard - the main landing page for authenticated users.
 *
 * Shows all campaigns the user belongs to, with role badges (GM / Player).
 * Provides inline forms to create a new campaign or join one via invite code.
 * A newly created campaign is prepended to the list optimistically; a joined
 * one is re-fetched, and a join that only *requested* membership (the GM
 * approves new members, #643) adds nothing and says so instead.
 */

import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import GameSystemSelect from "../components/GameSystemSelect.jsx";
import NeedsYou from "../components/NeedsYou.jsx";
import {
  createCampaign,
  fetchCampaigns,
  fetchNextSession,
  importCampaign,
  joinCampaign,
  listCampaignTrash,
  undeleteCampaign,
} from "../api/campaigns.js";
import { fetchGameSystems } from "../api/gameSystems.js";
import { inviteCodeFrom } from "../api/invites.js";

/**
 * Format a countdown from now to a future date.
 * Returns a string like "3d 4h", "6h 30m", "45m", "< 1m".
 */
function formatCountdown(isoDate) {
  const diff = new Date(isoDate) - Date.now();
  if (diff <= 0) return null;
  const totalMinutes = Math.floor(diff / 60000);
  const days = Math.floor(totalMinutes / 1440);
  const hours = Math.floor((totalMinutes % 1440) / 60);
  const minutes = totalMinutes % 60;
  if (days > 0) return `${days}d ${hours}h`;
  if (hours > 0) return `${hours}h ${minutes}m`;
  if (minutes > 0) return `${minutes}m`;
  return "< 1m";
}

function SessionCountdown({ campaignId }) {
  const [next, setNext] = useState(undefined); // undefined = loading, null = none
  const [, setTick] = useState(0);
  const timerRef = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchNextSession(campaignId, { signal: controller.signal })
      .then(setNext)
      .catch((e) => {
        if (e.name !== "AbortError") setNext(null);
      });
    return () => controller.abort();
  }, [campaignId]);

  useEffect(() => {
    if (!next?.confirmed_time) return;
    timerRef.current = setInterval(() => setTick((t) => t + 1), 60000);
    return () => clearInterval(timerRef.current);
  }, [next]);

  if (next === undefined) return null;
  if (!next) return null;

  const countdown = formatCountdown(next.confirmed_time);
  if (!countdown) return null;

  // A link, not a paragraph (#368). This was the only hint on the dashboard
  // that anything was coming up, and it took you nowhere — the session it names
  // is exactly where you would want to go from here.
  return (
    <Link
      to={`/sessions/${next.id}`}
      className="mt-0.5 inline-block text-xs text-indigo-400 hover:text-indigo-300 hover:underline transition"
    >
      {`Next session in ${countdown}`}
    </Link>
  );
}

function CampaignCard({ campaign, archived = false }) {
  // The card is a container, not itself a link, because the countdown inside it
  // is now its own link to the session (#368) and an anchor cannot be nested in
  // an anchor. The campaign link still covers the name, system and role badge,
  // so the clickable area is nearly the whole card as before.
  return (
    <div
      className={`rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 px-5 py-4 hover:border-gray-300 dark:hover:border-gray-700 transition ${archived ? "opacity-80" : ""}`}
    >
      <Link
        to={`/campaigns/${campaign.id}`}
        className="flex items-center justify-between gap-3"
      >
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <p className="font-medium">{campaign.name}</p>
            {archived && (
              <span className="rounded-full bg-gray-200 dark:bg-gray-800 px-2.5 py-0.5 text-xs text-gray-600 dark:text-gray-400">
                Archived
              </span>
            )}
          </div>
          {campaign.game_system && (
            <p className="text-sm text-gray-600 dark:text-gray-400 flex items-center gap-1.5">
              {campaign.game_system}
              {campaign.game_system_ref && (
                <span className="rounded-full bg-indigo-900/30 px-1.5 py-0.5 text-[10px] font-medium text-indigo-300">
                  Linked
                </span>
              )}
            </p>
          )}
        </div>
        <span
          className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium ${
            campaign.my_role === "gm"
              ? "bg-amber-900/50 text-amber-300"
              : "bg-gray-200 dark:bg-gray-800 text-gray-600 dark:text-gray-400"
          }`}
        >
          {campaign.my_role === "gm" ? "GM" : "Player"}
        </span>
      </Link>
      {!archived && <SessionCountdown campaignId={campaign.id} />}
    </div>
  );
}

export default function Dashboard() {
  const [campaigns, setCampaigns] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const [showCreate, setShowCreate] = useState(false);
  const [createForm, setCreateForm] = useState({
    name: "",
    game_system: "",
    game_system_id: "",
    description: "",
  });
  const [createError, setCreateError] = useState(null);
  const [creating, setCreating] = useState(false);

  // Game system registry (#135) — fetched once, shared by the create form's
  // GameSystemSelect.
  const [gameSystems, setGameSystems] = useState([]);
  const [gameSystemsLoading, setGameSystemsLoading] = useState(true);

  const [showJoin, setShowJoin] = useState(false);
  const [inviteCode, setInviteCode] = useState("");
  const [joinError, setJoinError] = useState(null);
  const [joinNotice, setJoinNotice] = useState(null);
  const [joining, setJoining] = useState(false);

  const [showImport, setShowImport] = useState(false);
  const [importFile, setImportFile] = useState(null);
  const [importError, setImportError] = useState(null);
  const [importing, setImporting] = useState(false);
  const [importResult, setImportResult] = useState(null);

  // ── Deleted campaigns awaiting purge (#405) ────────────────────────────────
  // The undo half of the trash. Without somewhere to see it, the grace period
  // exists only in the database and a GM who deletes the wrong campaign has no
  // way to act on it before the purge does.
  const [trash, setTrash] = useState([]);
  const [restoringId, setRestoringId] = useState(null);
  const [trashError, setTrashError] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchCampaigns({ signal: controller.signal })
      .then(setCampaigns)
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    fetchGameSystems({ signal: controller.signal })
      .then((data) => setGameSystems(data ?? []))
      .catch((e) => {
        if (e.name !== "AbortError") setGameSystems([]);
      })
      .finally(() => setGameSystemsLoading(false));
    return () => controller.abort();
  }, []);

  useEffect(() => {
    // An empty trash is the normal case, so a failure here must not take the
    // dashboard down with it — the section simply stays hidden.
    let cancelled = false;
    listCampaignTrash()
      .then((rows) => {
        if (!cancelled) setTrash(rows ?? []);
      })
      .catch(() => {
        if (!cancelled) setTrash([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const handleUndelete = async (campaignId) => {
    setRestoringId(campaignId);
    setTrashError(null);
    try {
      const restored = await undeleteCampaign(campaignId);
      setTrash((prev) => prev.filter((c) => c.id !== campaignId));
      // Re-fetch rather than splicing the restored row in: the dashboard card
      // carries a role badge and next-session data this response does not.
      setCampaigns(await fetchCampaigns());
      return restored;
    } catch (e) {
      setTrashError(e.message);
    } finally {
      setRestoringId(null);
    }
  };

  const handleCreate = async (e) => {
    e.preventDefault();
    setCreating(true);
    setCreateError(null);
    try {
      const campaign = await createCampaign({
        name: createForm.name,
        // Linking a registry system omits/blanks the free-text column;
        // free-text mode (the default) sends the typed text and no id.
        game_system: createForm.game_system_id ? null : (createForm.game_system || null),
        game_system_id: createForm.game_system_id || null,
        description: createForm.description || null,
      });
      setCampaigns((prev) => [
        { ...campaign, my_role: "gm" },
        ...prev,
      ]);
      setShowCreate(false);
      setCreateForm({ name: "", game_system: "", game_system_id: "", description: "" });
    } catch (e) {
      setCreateError(e.message);
    } finally {
      setCreating(false);
    }
  };

  const handleJoin = async (e) => {
    e.preventDefault();
    setJoining(true);
    setJoinError(null);
    setJoinNotice(null);
    try {
      // Takes the bare code or the whole link a GM copied from their list.
      const result = await joinCampaign(inviteCodeFrom(inviteCode));
      if (result.outcome === "joined") {
        // Re-fetch rather than splicing a row in: the join answers with the
        // outcome only (#643), not the card's fields.
        setCampaigns(await fetchCampaigns());
        setShowJoin(false);
      } else if (result.outcome === "requested") {
        // Not a member yet, so there is no card to add. Say what happens next.
        setJoinNotice(
          `Request sent. The GM of ${result.campaign_name} approves new members — ` +
            "it will appear here once they let you in.",
        );
      } else {
        setJoinNotice(`You're already in ${result.campaign_name}.`);
      }
      setInviteCode("");
    } catch (e) {
      setJoinError(e.message);
    } finally {
      setJoining(false);
    }
  };

  const handleImport = async (e) => {
    e.preventDefault();
    if (!importFile) return;
    setImporting(true);
    setImportError(null);
    setImportResult(null);
    try {
      const result = await importCampaign(importFile);
      setImportResult(result);
      // Refresh campaign list so the new campaign appears.
      const updated = await fetchCampaigns();
      setCampaigns(updated);
    } catch (e) {
      setImportError(e.message);
    } finally {
      setImporting(false);
    }
  };

  const activeCampaigns = campaigns.filter((c) => !c.is_archived);
  const archivedCampaigns = campaigns.filter((c) => c.is_archived);

  return (
    <div className="bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      <main className="mx-auto max-w-3xl px-6 py-8">
        <div className="mb-6 flex items-center justify-between">
          {/* The nav bar carries the "Quest Board" wordmark now (#378), so the
              dashboard's own heading says what this page is instead. */}
          <h1 className="text-lg font-semibold">Your Campaigns</h1>
          <div className="flex gap-2">
            <button
              onClick={() => { setShowImport((v) => !v); setShowJoin(false); setShowCreate(false); setImportResult(null); setImportError(null); setImportFile(null); }}
              className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition"
            >
              Import
            </button>
            <button
              onClick={() => { setShowJoin(true); setShowCreate(false); setShowImport(false); }}
              className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition"
            >
              Join
            </button>
            <button
              onClick={() => { setShowCreate(true); setShowJoin(false); setShowImport(false); }}
              className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 transition"
            >
              New Campaign
            </button>
          </div>
        </div>

        {showCreate && (
          <form
            onSubmit={handleCreate}
            className="mb-6 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-3"
          >
            <h3 className="font-medium">New Campaign</h3>
            <input
              required
              placeholder="Campaign name"
              value={createForm.name}
              onChange={(e) => setCreateForm((f) => ({ ...f, name: e.target.value }))}
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
            <GameSystemSelect
              idPrefix="create"
              systems={gameSystems}
              loading={gameSystemsLoading}
              systemId={createForm.game_system_id}
              onSystemIdChange={(gameSystemId) => setCreateForm((f) => ({ ...f, game_system_id: gameSystemId }))}
              freeText={createForm.game_system}
              onFreeTextChange={(value) => setCreateForm((f) => ({ ...f, game_system: value }))}
            />
            <textarea
              placeholder="Description (optional)"
              rows={2}
              value={createForm.description}
              onChange={(e) => setCreateForm((f) => ({ ...f, description: e.target.value }))}
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
            />
            {createError && <p className="text-sm text-red-400">{createError}</p>}
            <div className="flex gap-2 justify-end">
              <button
                type="button"
                onClick={() => setShowCreate(false)}
                className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={creating}
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
              >
                {creating ? "Creating..." : "Create"}
              </button>
            </div>
          </form>
        )}

        {showJoin && (
          <form
            onSubmit={handleJoin}
            className="mb-6 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-3"
          >
            <h3 className="font-medium">Join a Campaign</h3>
            <input
              required
              placeholder="Invite link or code"
              aria-label="Invite link or code"
              value={inviteCode}
              onChange={(e) => setInviteCode(e.target.value)}
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
            {joinError && <p className="text-sm text-red-400">{joinError}</p>}
            {joinNotice && (
              <p role="status" className="text-sm text-gray-700 dark:text-gray-300">
                {joinNotice}
              </p>
            )}
            <div className="flex gap-2 justify-end">
              <button
                type="button"
                onClick={() => setShowJoin(false)}
                className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={joining}
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
              >
                {joining ? "Joining..." : "Join"}
              </button>
            </div>
          </form>
        )}

        {showImport && (
          <form
            onSubmit={handleImport}
            className="mb-6 rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-3"
          >
            <h3 className="font-medium">Import Campaign from Backup</h3>
            <p className="text-sm text-gray-500 dark:text-gray-400">
              Upload a Quest Board export zip. A new campaign will be created and you will become its owner and its GM.
              Existing members will appear as unlinked stubs — assign them to accounts in campaign settings.
            </p>
            {importResult ? (
              <div className="rounded-lg bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 px-4 py-3 space-y-1">
                <p className="text-sm font-medium text-green-700 dark:text-green-300">
                  Import successful: <span className="font-bold">{importResult.name}</span>
                </p>
                {importResult.unlinked_member_count > 0 && (
                  <p className="text-xs text-green-600 dark:text-green-400">
                    {importResult.unlinked_member_count} member stub{importResult.unlinked_member_count !== 1 ? "s" : ""} imported — assign them in campaign settings.
                  </p>
                )}
              </div>
            ) : (
              <>
                <input
                  type="file"
                  accept=".zip"
                  required
                  onChange={(e) => setImportFile(e.target.files?.[0] ?? null)}
                  className="block w-full text-sm text-gray-600 dark:text-gray-400
                    file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0
                    file:text-sm file:font-medium
                    file:bg-gray-200 dark:file:bg-gray-700
                    file:text-gray-700 dark:file:text-gray-200
                    hover:file:bg-gray-300 dark:hover:file:bg-gray-600 file:cursor-pointer"
                />
                {importError && <p className="text-sm text-red-400">{importError}</p>}
                <div className="flex gap-2 justify-end">
                  <button
                    type="button"
                    onClick={() => setShowImport(false)}
                    className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={importing || !importFile}
                    className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                  >
                    {importing ? "Importing..." : "Import"}
                  </button>
                </div>
              </>
            )}
          </form>
        )}

        {/* Everything waiting on this user, across their campaigns (#368).
            Renders nothing at all when nothing is pending. */}
        <NeedsYou />

        {loading && <p className="text-gray-500 text-sm">Loading campaigns...</p>}
        {error && <p className="text-red-400 text-sm">{error}</p>}
        {!loading && campaigns.length === 0 && (
          <p className="text-gray-500 text-sm">
            No campaigns yet. Create one or join with an invite code.
          </p>
        )}

        <ul className="space-y-3">
          {activeCampaigns.map((campaign) => (
            <li key={campaign.id}>
              <CampaignCard campaign={campaign} />
            </li>
          ))}
        </ul>

        {!loading && !error && activeCampaigns.length === 0 && archivedCampaigns.length > 0 && (
          <p className="mt-4 text-gray-500 text-sm">
            No active campaigns. Archived campaigns are listed below.
          </p>
        )}

        {archivedCampaigns.length > 0 && (
          <section className="mt-8 space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-400">
                Archived Campaigns
              </h3>
              <span className="text-xs text-gray-500 dark:text-gray-500">
                Hidden from the default active list
              </span>
            </div>
            <ul className="space-y-3">
              {archivedCampaigns.map((campaign) => (
                <li key={campaign.id}>
                  <CampaignCard campaign={campaign} archived />
                </li>
              ))}
            </ul>
          </section>
        )}

        {/* ── Deleted campaigns, still recoverable (#405) ───────────────────── */}
        {trash.length > 0 && (
          <section className="mt-8 space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold uppercase tracking-wide text-red-400">
                Deleted Campaigns
              </h3>
              <span className="text-xs text-gray-500 dark:text-gray-500">
                Restorable until they are purged
              </span>
            </div>
            {trashError && <p className="text-sm text-red-400">{trashError}</p>}
            <ul className="space-y-3">
              {trash.map((c) => (
                <li
                  key={c.id}
                  className="flex items-center justify-between gap-4 rounded-xl border border-red-900/50 bg-white dark:bg-gray-900 px-4 py-3"
                >
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">{c.name}</p>
                    <p className="text-xs text-gray-500 dark:text-gray-500">
                      {/* formatCountdown returns null once the date has
                          passed — that window is real, since the purge is a
                          daily sweep, and it must not render as an empty
                          "deleted in ". */}
                      {c.purge_at && formatCountdown(c.purge_at)
                        ? `Permanently deleted in ${formatCountdown(c.purge_at)}`
                        : "Awaiting the next purge"}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleUndelete(c.id)}
                    disabled={restoringId === c.id}
                    className="shrink-0 rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition disabled:opacity-50"
                  >
                    {restoringId === c.id ? "Restoring…" : "Restore"}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}

        {/* The one in-app entry point to the end-user guides (#390). Quiet and
            at the bottom on purpose: it is for the first week, not every day,
            and the dashboard already has three buttons competing at the top. */}
        <p className="mt-10 border-t border-gray-200 dark:border-gray-800 pt-4 text-xs text-gray-500 dark:text-gray-500">
          Help:{" "}
          <Link to="/help/gm" className="text-indigo-500 hover:underline">
            Running your first campaign
          </Link>
          {" · "}
          <Link to="/help/player" className="text-indigo-500 hover:underline">
            Joining a campaign
          </Link>
        </p>
      </main>
    </div>
  );
}
