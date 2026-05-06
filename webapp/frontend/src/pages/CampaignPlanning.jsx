/**
 * CampaignPlanning — GM-only campaign planning workspace.
 *
 * Phase 1: Name generator with Redis-backed pre-generation so options are
 * ready instantly. On mount, a background prefetch is triggered for all
 * categories; each category's cache is read on demand.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useAuth } from "../hooks/useAuth.jsx";
import NavBar from "../components/NavBar.jsx";
import { fetchCampaign, fetchMembers } from "../api/campaigns.js";
import { fetchSessions } from "../api/sessions.js";
import { triggerNamePrefetch, getCachedNameOptions, saveCanonicalName } from "../api/planning.js";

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

// ── Name Generator ────────────────────────────────────────────────────────────

function NameGeneratorPanel({ campaignId }) {
  const [category, setCategory] = useState("npc");
  const [customPrompt, setCustomPrompt] = useState("");
  const [options, setOptions] = useState([]);
  const [activeCategory, setActiveCategory] = useState(null);
  const [editingDesc, setEditingDesc] = useState({});
  const [busy, setBusy] = useState(null); // "load" | "reroll:{name}" | "select:{name}"
  const [error, setError] = useState(null);
  const [message, setMessage] = useState(null);
  const [isCached, setIsCached] = useState(false);

  // Sessions list for the "attach to session" selector
  const [sessions, setSessions] = useState([]);
  const [selectedSessionId, setSelectedSessionId] = useState("");

  useEffect(() => {
    fetchSessions(campaignId)
      .then((list) => {
        const active = (list || []).filter(
          (s) => s.status === "confirmed" || s.status === "in_progress" || s.status === "proposed"
        );
        setSessions(active);
        if (active.length > 0) setSelectedSessionId(active[0].id);
      })
      .catch(() => {});
  }, [campaignId]);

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
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  }, [campaignId, category]);

  // If the user has a custom prompt, generate fresh instead of using cache.
  const handleGenerateCustom = useCallback(async () => {
    if (!customPrompt.trim()) {
      handleLoad();
      return;
    }
    setBusy("load");
    setError(null);
    setMessage(null);
    setEditingDesc({});
    try {
      // Fall through to the synchronous endpoint via getCachedNameOptions won't
      // work for custom prompts — we call the session-scoped endpoint only when
      // a session is selected. Otherwise surface a clear message.
      if (!selectedSessionId) {
        setError("Select a session above to use a custom prompt, or clear the prompt for random suggestions.");
        return;
      }
      // Reuse the session-scoped generate endpoint for custom prompts.
      const { generateNameOptions } = await import("../api/sessions.js");
      const result = await generateNameOptions(selectedSessionId, {
        category,
        prompt: customPrompt.trim(),
        count: 6,
      });
      setOptions(result.options ?? []);
      setActiveCategory(category);
      setIsCached(false);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  }, [campaignId, category, customPrompt, selectedSessionId, handleLoad]);

  const handleRerollDescription = useCallback(async (opt) => {
    if (!selectedSessionId) {
      setError("Select a session to re-roll descriptions.");
      return;
    }
    const key = `reroll:${opt.name}`;
    setBusy(key);
    setError(null);
    try {
      const { generateNameOptions } = await import("../api/sessions.js");
      const result = await generateNameOptions(selectedSessionId, {
        category: activeCategory,
        prompt: `Generate a description for: ${opt.name}.`,
        count: 1,
      });
      const refreshed = result.options?.[0];
      if (refreshed) {
        setOptions((prev) =>
          prev.map((o) => (o.name === opt.name ? { ...o, description: refreshed.description } : o))
        );
        setEditingDesc((prev) => { const next = { ...prev }; delete next[opt.name]; return next; });
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  }, [activeCategory, selectedSessionId]);

  const handleSelect = useCallback(async (opt) => {
    if (!selectedSessionId) {
      setError("Select a session to save a name to campaign lore.");
      return;
    }
    const key = `select:${opt.name}`;
    setBusy(key);
    setError(null);
    setMessage(null);
    const description = editingDesc[opt.name] ?? opt.description ?? "";
    try {
      await saveCanonicalName(selectedSessionId, {
        category: activeCategory,
        prompt: customPrompt.trim() || null,
        selected_name: opt.name,
        selected_description: description,
        options: options.map((o) => ({
          name: o.name,
          description: editingDesc[o.name] ?? o.description ?? "",
        })),
      });
      setMessage(`Saved "${opt.name}" and added it to the campaign lore.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  }, [activeCategory, customPrompt, editingDesc, options, selectedSessionId]);

  return (
    <div className="space-y-6">
      {/* Session selector */}
      <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-3">
        <div>
          <h3 className="text-sm font-medium text-gray-900 dark:text-white">Session context</h3>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
            Names saved to lore are attached to the selected session. Custom prompts and description re-rolls also use this session.
          </p>
        </div>
        {sessions.length > 0 ? (
          <select
            value={selectedSessionId}
            onChange={(e) => setSelectedSessionId(e.target.value)}
            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {sessions.map((s) => (
              <option key={s.id} value={s.id}>
                {s.title || s.scheduled_for || s.id}
              </option>
            ))}
          </select>
        ) : (
          <p className="text-xs text-gray-500 dark:text-gray-600">
            No active sessions — create one to save names to lore.
          </p>
        )}
      </div>

      {/* Name generator */}
      <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
        <div>
          <h3 className="text-sm font-medium text-gray-900 dark:text-white">Name Generator</h3>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">
            Options are pre-generated in the background for instant results. Leave the prompt blank to use the cached random suggestions, or enter a prompt to generate custom options.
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

        <div className="space-y-3">
          <label className="flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500">
            Category
            <select
              value={category}
              onChange={(e) => { setCategory(e.target.value); setOptions([]); setError(null); setMessage(null); }}
              className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              {NAME_CATEGORY_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          </label>

          <textarea
            rows={2}
            value={customPrompt}
            onChange={(e) => setCustomPrompt(e.target.value)}
            placeholder="Optional — describe what needs a name, e.g. 'smuggler cove outside the capital'. Leave blank for pre-generated random suggestions."
            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
          />

          <div className="flex items-center justify-between">
            {isCached && options.length > 0 && (
              <span className="text-xs text-gray-500 dark:text-gray-600">
                Served from cache — instant result
              </span>
            )}
            <div className="flex gap-2 ml-auto">
              <button
                type="button"
                onClick={customPrompt.trim() ? handleGenerateCustom : handleLoad}
                disabled={busy === "load"}
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
              >
                {busy === "load"
                  ? "Loading…"
                  : customPrompt.trim()
                  ? "Generate Options"
                  : "Load Suggestions"}
              </button>
            </div>
          </div>
        </div>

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
                        disabled={Boolean(busy) || !selectedSessionId}
                        className="shrink-0 rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                      >
                        {isSelecting ? "Saving…" : "Use this name"}
                      </button>
                    </div>
                    <textarea
                      rows={2}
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
      </div>
    </div>
  );
}

// ── Page shell ────────────────────────────────────────────────────────────────

export default function CampaignPlanning() {
  const { id: campaignId } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();

  const [campaign, setCampaign] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [prefetchStatus, setPrefetchStatus] = useState("idle"); // "idle" | "queued" | "error"
  const prefetchFiredRef = useRef(false);

  useEffect(() => {
    Promise.all([fetchCampaign(campaignId), fetchMembers(campaignId)])
      .then(([c, members]) => {
        const isGm = members.some((m) => m.user_id === user?.id && m.role === "gm");
        if (!isGm) {
          navigate(`/campaigns/${campaignId}`, { replace: true });
          return;
        }
        setCampaign(c);

        // Trigger prefetch once per page load.
        if (!prefetchFiredRef.current) {
          prefetchFiredRef.current = true;
          triggerNamePrefetch(campaignId)
            .then(() => setPrefetchStatus("queued"))
            .catch(() => setPrefetchStatus("error"));
        }
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [campaignId, user?.id, navigate]);

  if (loading) {
    return (
      <div className="min-h-screen bg-white dark:bg-gray-950 text-gray-900 dark:text-white flex items-center justify-center">
        <p className="text-gray-500">Loading…</p>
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
          <h1 className="text-sm font-semibold text-gray-900 dark:text-white">GM Planning</h1>
        </div>
        {prefetchStatus === "queued" && (
          <span className="text-xs text-gray-400 dark:text-gray-600">
            Pre-generating name suggestions in background…
          </span>
        )}
      </header>

      <NavBar />

      <main className="max-w-2xl mx-auto px-4 py-8 space-y-8">
        <NameGeneratorPanel campaignId={campaignId} />
      </main>
    </div>
  );
}
