import { useEffect, useState, useCallback } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";
import BlockedState from "../components/BlockedState.jsx";
import {
  fetchCampaign,
  fetchMembers,
  fetchLoreEntries,
  fetchMilestones,
  createLoreEntry,
} from "../api/campaigns.js";
import { fetchSessions } from "../api/sessions.js";
import {
  buildLinkSuggestions,
  applySuggestionToBody,
  applySuggestionsToBody,
} from "../utils/wikiLinkSuggestions.js";

// ── Constants ──────────────────────────────────────────────────────────────────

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

function makeClientId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `tmp-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function blankSidebarField() {
  return { id: makeClientId(), label: "", value: "", visibility: "public", related_entry_id: "", start_session_id: "", end_session_id: "" };
}

function blankTimelineEvent() {
  return { id: makeClientId(), title: "", details: "", visibility: "public", related_entry_id: "", session_id: "", milestone_id: "", start_session_id: "", end_session_id: "" };
}

function buildSidebarFieldPayload(fields) {
  return (fields ?? [])
    .map((f) => ({ id: f.id || makeClientId(), label: f.label.trim(), value: f.value.trim(), visibility: f.visibility || "public", related_entry_id: f.related_entry_id || null, start_session_id: f.start_session_id || null, end_session_id: f.end_session_id || null }))
    .filter((f) => f.label && f.value);
}

function buildTimelineEventPayload(events) {
  return (events ?? [])
    .map((e) => ({ id: e.id || makeClientId(), title: e.title.trim(), details: e.details.trim() || null, visibility: e.visibility || "public", related_entry_id: e.related_entry_id || null, session_id: e.session_id || null, milestone_id: e.milestone_id || null, start_session_id: e.start_session_id || null, end_session_id: e.end_session_id || null }))
    .filter((e) => e.title);
}

const BLANK_FORM = {
  entry_type: "npc",
  title: "",
  pronouns: "",
  body: "",
  gm_notes: "",
  player_private_notes: "",
  linked_session_id: "",
  sidebar_fields: [],
  timeline_events: [],
};

export default function WikiNewEntry() {
  const { id: campaignId } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();

  const [campaign, setCampaign] = useState(null);
  const [entries, setEntries] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [milestones, setMilestones] = useState([]);
  const [members, setMembers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const [form, setForm] = useState(BLANK_FORM);
  const [createError, setCreateError] = useState(null);
  const [creating, setCreating] = useState(false);

  const [suggestions, setSuggestions] = useState([]);
  const [dismissedSuggestions, setDismissedSuggestions] = useState(new Set());
  // What the last check found, when it found nothing. "Check for link
  // suggestions" is a button whose success case is often an empty list, and an
  // empty list rendered as no change at all — indistinguishable from a dead
  // button (#377). Cleared when the body changes, since the answer is then
  // out of date — which the note carries the body for, rather than an effect
  // going back to clear it (#182).
  const [check, setCheck] = useState({ body: null, note: null });

  useEffect(() => {
    Promise.all([
      fetchCampaign(campaignId),
      fetchLoreEntries(campaignId),
      fetchMembers(campaignId),
      fetchSessions(campaignId),
      fetchMilestones(campaignId),
    ])
      .then(([c, e, m, s, ms]) => {
        setCampaign(c);
        setEntries(e);
        setMembers(m);
        setSessions(s);
        setMilestones(ms);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [campaignId]);

  const isGm = members.some((m) => m.user_id === user?.id && m.role === "gm");

  const refreshSuggestions = useCallback(() => {
    const all = buildLinkSuggestions({ body: form.body, entries, currentEntryId: null });
    const fresh = all.filter((s) => !dismissedSuggestions.has(s.id));
    setSuggestions(fresh);
    setCheck({
      body: form.body,
      note:
        fresh.length > 0
          ? null
          : all.length > 0
            ? "No new suggestions — you have dismissed the rest."
            : "No link suggestions found.",
    });
  }, [form.body, entries, dismissedSuggestions]);

  // A body that has changed has not been checked, whatever the last check said
  // — a comparison, rather than an effect that clears the note afterwards.
  const checkNote = check.body === form.body ? check.note : null;

  const applySuggestion = useCallback((s) => {
    setForm((prev) => ({ ...prev, body: applySuggestionToBody(prev.body, s) }));
    setSuggestions((prev) => prev.filter((x) => x.id !== s.id));
  }, []);

  const dismissSuggestion = useCallback((s) => {
    setDismissedSuggestions((prev) => new Set([...prev, s.id]));
    setSuggestions((prev) => prev.filter((x) => x.id !== s.id));
  }, []);

  const applyAllSuggestions = useCallback(() => {
    setForm((prev) => ({ ...prev, body: applySuggestionsToBody(prev.body, suggestions) }));
    setSuggestions([]);
  }, [suggestions]);

  async function handleCreate(e) {
    e.preventDefault();
    setCreateError(null);
    setCreating(true);
    const showPronouns = form.entry_type === "npc" || form.entry_type === "player_character";
    try {
      const payload = {
        entry_type: form.entry_type,
        title: form.title.trim(),
        pronouns: showPronouns ? (form.pronouns.trim() || null) : null,
        body: form.body.trim(),
        gm_notes: form.gm_notes.trim() || null,
        player_private_notes: form.player_private_notes.trim() || null,
        sidebar_fields: form.entry_type === "player_character" ? buildSidebarFieldPayload(form.sidebar_fields) : [],
        timeline_events: form.entry_type === "player_character" ? buildTimelineEventPayload(form.timeline_events) : [],
        linked_session_id: form.linked_session_id || null,
      };
      const created = await createLoreEntry(campaignId, payload);
      navigate(`/campaigns/${campaignId}/wiki/${created.id}`);
    } catch (err) {
      setCreateError(err.message);
    } finally {
      setCreating(false);
    }
  }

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

  if (!isGm) {
    return (
      <BlockedState
        message="Only the GM can add a new wiki article."
        detail="You can read the campaign wiki, and edit your own character's article if your GM has given you one."
        links={[
          { to: `/campaigns/${campaignId}/wiki`, label: "Back to the wiki" },
          { to: `/campaigns/${campaignId}`, label: "Back to the campaign" },
          { to: "/dashboard", label: "Back to dashboard" },
        ]}
      />
    );
  }

  const playerCharacterOptions = entries
    .filter((e) => e.title !== form.title)
    .sort((a, b) => a.title.localeCompare(b.title));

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
            Wiki
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <span className="font-semibold">New article</span>
        </div>
      </header>

      {/* Body */}
      <div className="max-w-3xl mx-auto px-6 py-10">

        <div className="border-b border-gray-200 dark:border-gray-700 pb-5 mb-8">
          <h1 className="text-2xl font-bold">New wiki article</h1>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
            Create a new wiki entry directly from the article editor. After saving, you'll land on the article page.
          </p>
        </div>

        <form onSubmit={handleCreate} className="space-y-6">

          {/* Type + Title */}
          <div className="grid gap-4 md:grid-cols-[12rem_1fr]">
            <label className="text-sm font-medium text-gray-600 dark:text-gray-300 pt-2">Entry type</label>
            <select
              value={form.entry_type}
              onChange={(e) => setForm((f) => ({ ...f, entry_type: e.target.value, sidebar_fields: [], timeline_events: [] }))}
              className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-3 py-2 text-sm"
            >
              {LORE_TYPES.map((t) => (
                <option key={t} value={t}>{TYPE_LABELS[t]}</option>
              ))}
            </select>

            <label className="text-sm font-medium text-gray-600 dark:text-gray-300 pt-2">Name</label>
            <input
              required
              value={form.title}
              onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
              placeholder="Article title"
              className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-3 py-2 text-sm"
            />

            {(form.entry_type === "npc" || form.entry_type === "player_character") && (
              <>
                <label className="text-sm font-medium text-gray-600 dark:text-gray-300 pt-2">Pronouns</label>
                <input
                  value={form.pronouns}
                  onChange={(e) => setForm((f) => ({ ...f, pronouns: e.target.value }))}
                  placeholder="e.g. they/them"
                  className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-3 py-2 text-sm"
                />
              </>
            )}

            <label className="text-sm font-medium text-gray-600 dark:text-gray-300 pt-2">Body</label>
            <textarea
              required
              rows={14}
              value={form.body}
              onChange={(e) => setForm((f) => ({ ...f, body: e.target.value }))}
              placeholder="Describe this entry…"
              className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-3 py-2 text-sm leading-relaxed resize-y"
            />
          </div>

          {/* Link suggestions */}
          {suggestions.length > 0 && (
            <div className="rounded-lg border border-indigo-800 bg-indigo-950/30 p-4 space-y-3">
              <div className="flex items-center justify-between gap-3">
                <p className="text-xs font-semibold text-indigo-300 uppercase tracking-wide">
                  Link suggestions ({suggestions.length})
                </p>
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={applyAllSuggestions}
                    className="rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-medium hover:bg-indigo-500 transition"
                  >
                    Apply all
                  </button>
                  <button
                    type="button"
                    onClick={refreshSuggestions}
                    className="rounded-lg border border-indigo-700 px-2.5 py-1 text-xs text-indigo-300 hover:bg-indigo-900/40 transition"
                  >
                    Refresh
                  </button>
                </div>
              </div>
              <div className="space-y-2">
                {suggestions.map((s) => (
                  <div key={s.id} className="flex items-start gap-2 text-xs">
                    <span className="flex-1 text-gray-300">
                      <span className="font-medium text-white">{s.matched_text}</span>
                      {s.context_snippet && (
                        <span className="ml-1 text-gray-500">— {s.context_snippet}</span>
                      )}
                    </span>
                    <div className="flex gap-1.5 shrink-0">
                      <button
                        type="button"
                        onClick={() => applySuggestion(s)}
                        className="rounded bg-indigo-700 px-2 py-0.5 text-xs hover:bg-indigo-600 transition"
                      >
                        Apply
                      </button>
                      <button
                        type="button"
                        onClick={() => dismissSuggestion(s)}
                        className="rounded border border-gray-700 px-2 py-0.5 text-xs text-gray-400 hover:bg-gray-800 transition"
                      >
                        Dismiss
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {suggestions.length === 0 && form.body && (
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={refreshSuggestions}
                className="text-xs text-indigo-400 hover:text-indigo-300 transition"
              >
                Check for link suggestions
              </button>
              {checkNote && (
                <span role="status" className="text-xs text-gray-500 dark:text-gray-500">
                  {checkNote}
                </span>
              )}
            </div>
          )}

          {/* GM notes */}
          {isGm && (
            <div>
              <label className="block text-sm font-medium text-gray-600 dark:text-gray-300 mb-1">
                GM notes <span className="text-xs text-gray-500 font-normal">(private — players never see this)</span>
              </label>
              <textarea
                rows={4}
                value={form.gm_notes}
                onChange={(e) => setForm((f) => ({ ...f, gm_notes: e.target.value }))}
                placeholder="Secret motivations, hidden stats, plot hooks…"
                className="w-full rounded-lg border border-red-900/60 bg-red-950/20 px-3 py-2 text-sm resize-y text-gray-100 placeholder-gray-600"
              />
            </div>
          )}

          {/* Private character notes (player_character only, for owners) */}
          {form.entry_type === "player_character" && (
            <div>
              <label className="block text-sm font-medium text-gray-600 dark:text-gray-300 mb-1">
                Private character notes <span className="text-xs text-gray-500 font-normal">(visible to you and the GM)</span>
              </label>
              <textarea
                rows={4}
                value={form.player_private_notes}
                onChange={(e) => setForm((f) => ({ ...f, player_private_notes: e.target.value }))}
                placeholder="Secrets, plans, and private character context…"
                className="w-full rounded-lg border border-amber-900/60 bg-amber-950/20 px-3 py-2 text-sm resize-y text-gray-100 placeholder-gray-600"
              />
            </div>
          )}

          {/* Structured sidebar + timeline (player_character only) */}
          {form.entry_type === "player_character" && (
            <>
              <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 px-4 py-4 space-y-3">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <p className="text-sm font-medium">Structured Sidebar</p>
                    <p className="text-xs text-gray-500">Current public facts for the character infobox.</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setForm((f) => ({ ...f, sidebar_fields: [...(f.sidebar_fields ?? []), blankSidebarField()] }))}
                    className="rounded-lg border border-gray-300 dark:border-gray-700 px-2.5 py-1 text-xs hover:bg-gray-200 dark:hover:bg-gray-800 transition"
                  >
                    + Field
                  </button>
                </div>
                {(form.sidebar_fields ?? []).length === 0 ? (
                  <p className="text-xs text-gray-500">No sidebar fields yet.</p>
                ) : (
                  <div className="space-y-3">
                    {(form.sidebar_fields ?? []).map((field) => (
                      <div key={field.id} className="rounded-lg border border-gray-200 dark:border-gray-800 px-3 py-3 space-y-2">
                        <div className="grid gap-2 sm:grid-cols-2">
                          <input
                            type="text"
                            value={field.label}
                            onChange={(e) => setForm((f) => ({ ...f, sidebar_fields: (f.sidebar_fields ?? []).map((item) => item.id === field.id ? { ...item, label: e.target.value } : item) }))}
                            className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                            placeholder="Label"
                          />
                          <input
                            type="text"
                            value={field.value}
                            onChange={(e) => setForm((f) => ({ ...f, sidebar_fields: (f.sidebar_fields ?? []).map((item) => item.id === field.id ? { ...item, value: e.target.value } : item) }))}
                            className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                            placeholder="Value"
                          />
                        </div>
                        <div className="grid gap-2 sm:grid-cols-3">
                          <select
                            value={field.related_entry_id}
                            onChange={(e) => setForm((f) => ({ ...f, sidebar_fields: (f.sidebar_fields ?? []).map((item) => item.id === field.id ? { ...item, related_entry_id: e.target.value } : item) }))}
                            className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                          >
                            <option value="">No linked page</option>
                            {playerCharacterOptions.map((e) => (
                              <option key={e.id} value={e.id}>{e.title}</option>
                            ))}
                          </select>
                          <select
                            value={field.visibility ?? "public"}
                            onChange={(e) => setForm((f) => ({ ...f, sidebar_fields: (f.sidebar_fields ?? []).map((item) => item.id === field.id ? { ...item, visibility: e.target.value } : item) }))}
                            className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                          >
                            <option value="public">Public</option>
                            <option value="player_private">Player private</option>
                            {isGm && <option value="gm">GM only</option>}
                          </select>
                          <select
                            value={field.start_session_id}
                            onChange={(e) => setForm((f) => ({ ...f, sidebar_fields: (f.sidebar_fields ?? []).map((item) => item.id === field.id ? { ...item, start_session_id: e.target.value } : item) }))}
                            className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                          >
                            <option value="">Start session</option>
                            {sessions.map((s) => (
                              <option key={s.id} value={s.id}>{s.title || "Untitled session"}</option>
                            ))}
                          </select>
                          <div className="flex gap-2">
                            <select
                              value={field.end_session_id}
                              onChange={(e) => setForm((f) => ({ ...f, sidebar_fields: (f.sidebar_fields ?? []).map((item) => item.id === field.id ? { ...item, end_session_id: e.target.value } : item) }))}
                              className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                            >
                              <option value="">End session</option>
                              {sessions.map((s) => (
                                <option key={s.id} value={s.id}>{s.title || "Untitled session"}</option>
                              ))}
                            </select>
                            <button
                              type="button"
                              onClick={() => setForm((f) => ({ ...f, sidebar_fields: (f.sidebar_fields ?? []).filter((item) => item.id !== field.id) }))}
                              className="rounded border border-red-800 px-2 text-xs text-red-400 hover:bg-red-950 transition"
                            >
                              Remove
                            </button>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 px-4 py-4 space-y-3">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <p className="text-sm font-medium">Character Timeline</p>
                    <p className="text-xs text-gray-500">Public milestones, status changes, and identity shifts.</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setForm((f) => ({ ...f, timeline_events: [...(f.timeline_events ?? []), blankTimelineEvent()] }))}
                    className="rounded-lg border border-gray-300 dark:border-gray-700 px-2.5 py-1 text-xs hover:bg-gray-200 dark:hover:bg-gray-800 transition"
                  >
                    + Event
                  </button>
                </div>
                {(form.timeline_events ?? []).length === 0 ? (
                  <p className="text-xs text-gray-500">No timeline events yet.</p>
                ) : (
                  <div className="space-y-3">
                    {(form.timeline_events ?? []).map((event) => (
                      <div key={event.id} className="rounded-lg border border-gray-200 dark:border-gray-800 px-3 py-3 space-y-2">
                        <div className="grid gap-2 sm:grid-cols-2">
                          <input
                            type="text"
                            value={event.title}
                            onChange={(e) => setForm((f) => ({ ...f, timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, title: e.target.value } : item) }))}
                            className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                            placeholder="Event title"
                          />
                          <select
                            value={event.related_entry_id}
                            onChange={(e) => setForm((f) => ({ ...f, timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, related_entry_id: e.target.value } : item) }))}
                            className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                          >
                            <option value="">No linked page</option>
                            {playerCharacterOptions.map((e) => (
                              <option key={e.id} value={e.id}>{e.title}</option>
                            ))}
                          </select>
                        </div>
                        <textarea
                          rows={3}
                          value={event.details}
                          onChange={(e) => setForm((f) => ({ ...f, timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, details: e.target.value } : item) }))}
                          className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm resize-y"
                          placeholder="What changed, and why does it matter?"
                        />
                        <div className="grid gap-2 sm:grid-cols-5">
                          <select
                            value={event.session_id}
                            onChange={(e) => setForm((f) => ({ ...f, timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, session_id: e.target.value } : item) }))}
                            className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                          >
                            <option value="">Source session</option>
                            {sessions.map((s) => (
                              <option key={s.id} value={s.id}>{s.title || "Untitled session"}</option>
                            ))}
                          </select>
                          <select
                            value={event.milestone_id}
                            onChange={(e) => setForm((f) => ({ ...f, timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, milestone_id: e.target.value } : item) }))}
                            className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                          >
                            <option value="">Source milestone</option>
                            {milestones.map((m) => (
                              <option key={m.id} value={m.id}>{m.title}</option>
                            ))}
                          </select>
                          <select
                            value={event.visibility ?? "public"}
                            onChange={(e) => setForm((f) => ({ ...f, timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, visibility: e.target.value } : item) }))}
                            className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                          >
                            <option value="public">Public</option>
                            <option value="player_private">Player private</option>
                            {isGm && <option value="gm">GM only</option>}
                          </select>
                          <select
                            value={event.start_session_id}
                            onChange={(e) => setForm((f) => ({ ...f, timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, start_session_id: e.target.value } : item) }))}
                            className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                          >
                            <option value="">Effective from</option>
                            {sessions.map((s) => (
                              <option key={s.id} value={s.id}>{s.title || "Untitled session"}</option>
                            ))}
                          </select>
                          <div className="flex gap-2">
                            <select
                              value={event.end_session_id}
                              onChange={(e) => setForm((f) => ({ ...f, timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, end_session_id: e.target.value } : item) }))}
                              className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                            >
                              <option value="">Until</option>
                              {sessions.map((s) => (
                                <option key={s.id} value={s.id}>{s.title || "Untitled session"}</option>
                              ))}
                            </select>
                            <button
                              type="button"
                              onClick={() => setForm((f) => ({ ...f, timeline_events: (f.timeline_events ?? []).filter((item) => item.id !== event.id) }))}
                              className="rounded border border-red-800 px-2 text-xs text-red-400 hover:bg-red-950 transition"
                            >
                              Remove
                            </button>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}

          {createError && <p className="text-sm text-red-400">{createError}</p>}

          <div className="flex items-center justify-end gap-3 border-t border-gray-200 dark:border-gray-800 pt-5">
            <Link
              to={`/campaigns/${campaignId}/wiki`}
              className="rounded-lg border border-gray-300 dark:border-gray-700 px-4 py-2 text-sm hover:bg-gray-100 dark:hover:bg-gray-800 transition"
            >
              Cancel
            </Link>
            <button
              type="submit"
              disabled={creating}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
            >
              {creating ? "Creating…" : "Create article"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
