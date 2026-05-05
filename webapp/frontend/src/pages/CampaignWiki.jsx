/**
 * CampaignWiki — dedicated campaign wiki page.
 * Two-column layout: sidebar navigation by type, main content area.
 * GMs see gm_notes (private, locked-icon section). Players see only body.
 * NPC view (?type=npc) renders a compact card grid with appearance counts.
 * Relationships: inline per-entry directed links with optional inverse labels.
 */

import { useEffect, useState, useCallback } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useAuth } from "../hooks/useAuth.jsx";
import NavBar from "../components/NavBar.jsx";
import {
  fetchCampaign,
  fetchMembers,
  fetchLoreEntries,
  fetchMilestones,
  fetchLoreProposals,
  fetchLoreVersions,
  createLoreEntry,
  updateLoreEntry,
  deleteLoreEntry,
  approveLoreEntry,
  regenerateLoreSummary,
  fetchRelationships,
  fetchRelationshipProposals,
  createRelationship,
  updateRelationship,
  deleteRelationship,
  approveRelationship,
} from "../api/campaigns.js";
import { fetchSessions } from "../api/sessions.js";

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

const BLANK_REL_FORM = { to_entry_id: "", relation_label: "", inverse_label: "" };

function makeClientId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `tmp-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function blankSidebarField() {
  return {
    id: makeClientId(),
    label: "",
    value: "",
    related_entry_id: "",
    start_session_id: "",
    end_session_id: "",
  };
}

function blankTimelineEvent() {
  return {
    id: makeClientId(),
    title: "",
    details: "",
    related_entry_id: "",
    session_id: "",
    milestone_id: "",
    start_session_id: "",
    end_session_id: "",
  };
}

function normaliseSidebarField(field) {
  return {
    id: field.id || makeClientId(),
    label: field.label ?? "",
    value: field.value ?? "",
    related_entry_id: field.related_entry_id ?? "",
    start_session_id: field.start_session_id ?? "",
    end_session_id: field.end_session_id ?? "",
  };
}

function normaliseTimelineEvent(event) {
  return {
    id: event.id || makeClientId(),
    title: event.title ?? "",
    details: event.details ?? "",
    related_entry_id: event.related_entry_id ?? "",
    session_id: event.session_id ?? "",
    milestone_id: event.milestone_id ?? "",
    start_session_id: event.start_session_id ?? "",
    end_session_id: event.end_session_id ?? "",
  };
}

function buildSidebarFieldPayload(fields) {
  return (fields ?? [])
    .map((field) => ({
      id: field.id || makeClientId(),
      label: field.label.trim(),
      value: field.value.trim(),
      related_entry_id: field.related_entry_id || null,
      start_session_id: field.start_session_id || null,
      end_session_id: field.end_session_id || null,
    }))
    .filter((field) => field.label && field.value);
}

function buildTimelineEventPayload(events) {
  return (events ?? [])
    .map((event) => ({
      id: event.id || makeClientId(),
      title: event.title.trim(),
      details: event.details.trim() || null,
      related_entry_id: event.related_entry_id || null,
      session_id: event.session_id || null,
      milestone_id: event.milestone_id || null,
      start_session_id: event.start_session_id || null,
      end_session_id: event.end_session_id || null,
    }))
    .filter((event) => event.title);
}

// ── Sub-components ─────────────────────────────────────────────────────────────

function TypeBadge({ type }) {
  return (
    <span className={`inline-block rounded border px-2 py-0.5 text-xs font-medium ${TYPE_COLOURS[type] ?? TYPE_COLOURS.concept}`}>
      {TYPE_LABELS[type] ?? type}
    </span>
  );
}

function EntryForm({
  form,
  setForm,
  onSubmit,
  onCancel,
  error,
  submitting,
  submitLabel,
  showGmNotes,
  showPrivateNotes,
  entries,
  sessions,
  milestones,
}) {
  const playerCharacterOptions = (entries ?? [])
    .filter((entry) => entry.entry_type !== "player_character" || entry.title !== form.title)
    .sort((a, b) => a.title.localeCompare(b.title));

  return (
    <form onSubmit={onSubmit} className="space-y-3">
      <div className="flex gap-3">
        <div className="flex-1">
          <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">Type</label>
          <select
            value={form.entry_type}
            onChange={(e) => setForm((f) => ({ ...f, entry_type: e.target.value }))}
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
            value={form.title}
            onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
            className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm"
            placeholder="Entry title"
          />
        </div>
      </div>
      {(form.entry_type === "npc" || form.entry_type === "player_character") && (
        <div>
          <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">Pronouns</label>
          <input
            type="text"
            value={form.pronouns}
            onChange={(e) => setForm((f) => ({ ...f, pronouns: e.target.value }))}
            className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm"
            placeholder="e.g. she/her, they/them"
          />
        </div>
      )}
      <div>
        <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">Public content</label>
        <textarea
          required
          rows={5}
          value={form.body}
          onChange={(e) => setForm((f) => ({ ...f, body: e.target.value }))}
          className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm resize-y"
          placeholder="Describe this entry…"
        />
      </div>
      {showGmNotes && (
        <div>
          <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">
            🔒 GM notes <span className="text-gray-500">(private — players never see this)</span>
          </label>
          <textarea
            rows={3}
            value={form.gm_notes}
            onChange={(e) => setForm((f) => ({ ...f, gm_notes: e.target.value }))}
            className="w-full rounded-lg border border-red-900/60 bg-red-950/20 px-3 py-2 text-sm resize-y text-gray-100 placeholder-gray-600"
            placeholder="Secret motivations, hidden stats, plot hooks…"
          />
        </div>
      )}
      {showPrivateNotes && form.entry_type === "player_character" && (
        <div>
          <label className="block text-xs text-gray-600 dark:text-gray-400 mb-1">
            Private character notes <span className="text-gray-500">(visible to you and the GM)</span>
          </label>
          <textarea
            rows={4}
            value={form.player_private_notes}
            onChange={(e) => setForm((f) => ({ ...f, player_private_notes: e.target.value }))}
            className="w-full rounded-lg border border-amber-900/60 bg-amber-950/20 px-3 py-2 text-sm resize-y text-gray-100 placeholder-gray-600"
            placeholder="Secrets, plans, and private character context…"
          />
        </div>
      )}
      {form.entry_type === "player_character" && (
        <>
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 px-4 py-3 space-y-3">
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
                        onChange={(e) => setForm((f) => ({
                          ...f,
                          sidebar_fields: (f.sidebar_fields ?? []).map((item) => item.id === field.id ? { ...item, label: e.target.value } : item),
                        }))}
                        className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                        placeholder="Label"
                      />
                      <input
                        type="text"
                        value={field.value}
                        onChange={(e) => setForm((f) => ({
                          ...f,
                          sidebar_fields: (f.sidebar_fields ?? []).map((item) => item.id === field.id ? { ...item, value: e.target.value } : item),
                        }))}
                        className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                        placeholder="Value"
                      />
                    </div>
                    <div className="grid gap-2 sm:grid-cols-3">
                      <select
                        value={field.related_entry_id}
                        onChange={(e) => setForm((f) => ({
                          ...f,
                          sidebar_fields: (f.sidebar_fields ?? []).map((item) => item.id === field.id ? { ...item, related_entry_id: e.target.value } : item),
                        }))}
                        className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                      >
                        <option value="">No linked page</option>
                        {playerCharacterOptions.map((entry) => (
                          <option key={entry.id} value={entry.id}>{entry.title}</option>
                        ))}
                      </select>
                      <select
                        value={field.start_session_id}
                        onChange={(e) => setForm((f) => ({
                          ...f,
                          sidebar_fields: (f.sidebar_fields ?? []).map((item) => item.id === field.id ? { ...item, start_session_id: e.target.value } : item),
                        }))}
                        className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                      >
                        <option value="">Start session</option>
                        {(sessions ?? []).map((session) => (
                          <option key={session.id} value={session.id}>{session.title || "Untitled session"}</option>
                        ))}
                      </select>
                      <div className="flex gap-2">
                        <select
                          value={field.end_session_id}
                          onChange={(e) => setForm((f) => ({
                            ...f,
                            sidebar_fields: (f.sidebar_fields ?? []).map((item) => item.id === field.id ? { ...item, end_session_id: e.target.value } : item),
                          }))}
                          className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                        >
                          <option value="">End session</option>
                          {(sessions ?? []).map((session) => (
                            <option key={session.id} value={session.id}>{session.title || "Untitled session"}</option>
                          ))}
                        </select>
                        <button
                          type="button"
                          onClick={() => setForm((f) => ({
                            ...f,
                            sidebar_fields: (f.sidebar_fields ?? []).filter((item) => item.id !== field.id),
                          }))}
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
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 px-4 py-3 space-y-3">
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
                        onChange={(e) => setForm((f) => ({
                          ...f,
                          timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, title: e.target.value } : item),
                        }))}
                        className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                        placeholder="Event title"
                      />
                      <select
                        value={event.related_entry_id}
                        onChange={(e) => setForm((f) => ({
                          ...f,
                          timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, related_entry_id: e.target.value } : item),
                        }))}
                        className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                      >
                        <option value="">No linked page</option>
                        {playerCharacterOptions.map((entry) => (
                          <option key={entry.id} value={entry.id}>{entry.title}</option>
                        ))}
                      </select>
                    </div>
                    <textarea
                      rows={3}
                      value={event.details}
                      onChange={(e) => setForm((f) => ({
                        ...f,
                        timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, details: e.target.value } : item),
                      }))}
                      className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm resize-y"
                      placeholder="What changed, and why does it matter?"
                    />
                    <div className="grid gap-2 sm:grid-cols-4">
                      <select
                        value={event.session_id}
                        onChange={(e) => setForm((f) => ({
                          ...f,
                          timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, session_id: e.target.value } : item),
                        }))}
                        className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                      >
                        <option value="">Source session</option>
                        {(sessions ?? []).map((session) => (
                          <option key={session.id} value={session.id}>{session.title || "Untitled session"}</option>
                        ))}
                      </select>
                      <select
                        value={event.milestone_id}
                        onChange={(e) => setForm((f) => ({
                          ...f,
                          timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, milestone_id: e.target.value } : item),
                        }))}
                        className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                      >
                        <option value="">Source milestone</option>
                        {(milestones ?? []).map((milestone) => (
                          <option key={milestone.id} value={milestone.id}>{milestone.title}</option>
                        ))}
                      </select>
                      <select
                        value={event.start_session_id}
                        onChange={(e) => setForm((f) => ({
                          ...f,
                          timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, start_session_id: e.target.value } : item),
                        }))}
                        className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                      >
                        <option value="">Effective from</option>
                        {(sessions ?? []).map((session) => (
                          <option key={session.id} value={session.id}>{session.title || "Untitled session"}</option>
                        ))}
                      </select>
                      <div className="flex gap-2">
                        <select
                          value={event.end_session_id}
                          onChange={(e) => setForm((f) => ({
                            ...f,
                            timeline_events: (f.timeline_events ?? []).map((item) => item.id === event.id ? { ...item, end_session_id: e.target.value } : item),
                          }))}
                          className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                        >
                          <option value="">Until</option>
                          {(sessions ?? []).map((session) => (
                            <option key={session.id} value={session.id}>{session.title || "Untitled session"}</option>
                          ))}
                        </select>
                        <button
                          type="button"
                          onClick={() => setForm((f) => ({
                            ...f,
                            timeline_events: (f.timeline_events ?? []).filter((item) => item.id !== event.id),
                          }))}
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
      {error && <p className="text-xs text-red-400">{error}</p>}
      <div className="flex gap-2 justify-end">
        <button
          type="button"
          onClick={onCancel}
          className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:bg-gray-200 dark:hover:bg-gray-800 transition"
        >
          Cancel
        </button>
        <button
          type="submit"
          disabled={submitting}
          className="rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-3 py-1.5 text-sm font-medium transition"
        >
          {submitting ? "Saving…" : submitLabel}
        </button>
      </div>
    </form>
  );
}

// ── Relationship chip ──────────────────────────────────────────────────────────

function RelChip({ label, targetTitle, targetType, isGm, onDelete }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-gray-300 dark:border-gray-700 bg-gray-100 dark:bg-gray-800 px-2.5 py-1 text-xs">
      <span className="text-gray-500">{label}:</span>
      <span className={`font-medium ${TYPE_COLOURS[targetType]?.split(" ")[0] ?? "text-gray-300"}`}>
        {targetTitle}
      </span>
      {isGm && (
        <button
          onClick={onDelete}
          className="ml-0.5 text-gray-600 hover:text-red-400 transition leading-none"
          title="Remove relationship"
        >
          ×
        </button>
      )}
    </span>
  );
}

// ── NPC tracker card view ──────────────────────────────────────────────────────

function NpcCard({ entry, canEdit, canDelete, onEdit, onDelete, onExpand, expanded, campaignId }) {
  return (
    <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4 flex flex-col gap-2">
      <div className="flex items-start justify-between gap-2">
        <div>
          <Link
            to={`/campaigns/${campaignId}/wiki/${entry.id}`}
            className="font-medium hover:text-indigo-400 transition"
          >
            {entry.title}
          </Link>
          {entry.pronouns && (
            <span className="ml-2 text-xs text-gray-500">({entry.pronouns})</span>
          )}
        </div>
        <span className="text-xs text-gray-500 shrink-0">
          {entry.session_appearance_ids?.length ?? 0} session{entry.session_appearance_ids?.length !== 1 ? "s" : ""}
        </span>
      </div>
      {entry.summary && (
        <p className="text-xs text-gray-500 dark:text-gray-400 line-clamp-2">{entry.summary}</p>
      )}
      {expanded && (
        <div className="mt-2 border-t border-gray-200 dark:border-gray-700 pt-3 space-y-2">
          <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{entry.body}</p>
          {canDelete && entry.gm_notes && (
            <div className="rounded-lg border border-red-900/60 bg-red-950/20 px-3 py-2">
              <p className="text-xs font-medium text-red-400 mb-1">🔒 GM notes</p>
              <p className="text-sm text-gray-300 whitespace-pre-wrap">{entry.gm_notes}</p>
            </div>
          )}
          {canEdit && (
            <div className="flex gap-3 mt-2">
              <button onClick={() => onEdit(entry)} className="text-xs text-indigo-400 hover:text-indigo-300 transition">Edit</button>
              {canDelete && <button onClick={() => onDelete(entry.id)} className="text-xs text-red-500 hover:text-red-400 transition">Delete</button>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ── Main page ──────────────────────────────────────────────────────────────────

export default function CampaignWiki() {
  const { id: campaignId } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();

  const activeType = searchParams.get("type") ?? "all";
  const setActiveType = (t) => setSearchParams(t === "all" ? {} : { type: t });
  // ?edit=<entryId> comes from the article page's "Edit entry" button
  const editParamId = searchParams.get("edit");

  const [campaign, setCampaign] = useState(null);
  const [entries, setEntries] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [milestones, setMilestones] = useState([]);
  const [proposals, setProposals] = useState([]);
  const [members, setMembers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // Relationships
  const [relationships, setRelationships] = useState([]);
  const [relProposals, setRelProposals] = useState([]);
  const [addingRelForId, setAddingRelForId] = useState(null);
  const [relForm, setRelForm] = useState(BLANK_REL_FORM);
  const [relFormError, setRelFormError] = useState(null);
  const [submittingRel, setSubmittingRel] = useState(null);

  const [searchTerm, setSearchTerm] = useState("");

  // create
  const [showCreate, setShowCreate] = useState(false);
  const [createForm, setCreateForm] = useState(BLANK_FORM);
  const [createError, setCreateError] = useState(null);
  const [creating, setCreating] = useState(false);

  // edit
  const [editingId, setEditingId] = useState(null);
  const [editForm, setEditForm] = useState(BLANK_FORM);
  const [editError, setEditError] = useState(null);
  const [saving, setSaving] = useState(false);

  // expanded entries
  const [expandedIds, setExpandedIds] = useState(new Set());

  // proposal editing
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
      fetchRelationships(campaignId),
      fetchSessions(campaignId),
      fetchMilestones(campaignId),
    ])
      .then(([c, e, m, r, s, ms]) => {
        setCampaign(c);
        setEntries(e);
        setMembers(m);
        setRelationships(r);
        setSessions(s);
        setMilestones(ms);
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

  // Open edit form when redirected from article view with ?edit=<id>
  useEffect(() => {
    if (!editParamId || entries.length === 0) return;
    const target = entries.find((e) => e.id === editParamId);
    if (target && editingId !== target.id) {
      startEdit(target);
      // Remove the param so refreshing doesn't re-open the form
      setSearchParams((prev) => {
        const next = new URLSearchParams(prev);
        next.delete("edit");
        return next;
      }, { replace: true });
    }
  }, [editParamId, entries]);

  // Build entry lookup for relationship display
  const entryById = Object.fromEntries(entries.map((e) => [e.id, e]));
  const canSearchPrivateNotes = isGm || entries.some((e) => e.viewer_owner_role === "primary");

  const searchLower = searchTerm.toLowerCase();
  const filtered = entries.filter(
    (e) =>
      (activeType === "all" || e.entry_type === activeType) &&
      (!searchLower ||
        e.title.toLowerCase().includes(searchLower) ||
        (e.body ?? "").toLowerCase().includes(searchLower) ||
        (e.aliases ?? []).some((alias) => (alias.alias ?? "").toLowerCase().includes(searchLower)) ||
        (e.sidebar_fields ?? []).some((field) =>
          `${field.label ?? ""} ${field.value ?? ""}`.toLowerCase().includes(searchLower)
        ) ||
        (e.timeline_events ?? []).some((event) =>
          `${event.title ?? ""} ${event.details ?? ""}`.toLowerCase().includes(searchLower)
        ) ||
        (e.player_private_notes ?? "").toLowerCase().includes(searchLower))
  );

  // Count per type for sidebar
  const countsByType = {};
  for (const e of entries) {
    countsByType[e.entry_type] = (countsByType[e.entry_type] ?? 0) + 1;
  }

  function toggleExpand(id) {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });
  }

  function sortEntries(list) {
    return [...list].sort((a, b) =>
      a.entry_type.localeCompare(b.entry_type) || a.title.localeCompare(b.title)
    );
  }

  // ── Relationship helpers ─────────────────────────────────────────────────────

  function relationsForEntry(entryId) {
    const outgoing = relationships
      .filter((r) => r.from_entry_id === entryId)
      .map((r) => ({
        rel: r,
        label: r.relation_label,
        targetId: r.to_entry_id,
        direction: "out",
      }));
    const incoming = relationships
      .filter((r) => r.to_entry_id === entryId)
      .map((r) => ({
        rel: r,
        label: r.inverse_label || `← ${r.relation_label}`,
        targetId: r.from_entry_id,
        direction: "in",
      }));
    return [...outgoing, ...incoming];
  }

  async function handleAddRelationship(e) {
    e.preventDefault();
    setRelFormError(null);
    setSubmittingRel(addingRelForId);
    try {
      const created = await createRelationship(campaignId, {
        from_entry_id: addingRelForId,
        to_entry_id: relForm.to_entry_id,
        relation_label: relForm.relation_label.trim(),
        inverse_label: relForm.inverse_label.trim() || null,
      });
      setRelationships((prev) => [...prev, created]);
      setAddingRelForId(null);
      setRelForm(BLANK_REL_FORM);
    } catch (err) {
      setRelFormError(err.message);
    } finally {
      setSubmittingRel(null);
    }
  }

  async function handleDeleteRelationship(relId) {
    try {
      await deleteRelationship(campaignId, relId);
      setRelationships((prev) => prev.filter((r) => r.id !== relId));
    } catch (err) {
      alert(err.message);
    }
  }

  async function handleApproveRelProposal(rel) {
    try {
      const approved = await approveRelationship(campaignId, rel.id);
      setRelProposals((prev) => prev.filter((r) => r.id !== rel.id));
      setRelationships((prev) => [...prev, approved]);
    } catch (err) {
      alert(err.message);
    }
  }

  async function handleDiscardRelProposal(relId) {
    if (!confirm("Discard this relationship proposal?")) return;
    try {
      await deleteRelationship(campaignId, relId);
      setRelProposals((prev) => prev.filter((r) => r.id !== relId));
    } catch (err) {
      alert(err.message);
    }
  }

  // ── Entry handlers ────────────────────────────────────────────────────────────

  async function handleCreate(e) {
    e.preventDefault();
    setCreateError(null);
    setCreating(true);
    try {
      const showPronouns = createForm.entry_type === "npc" || createForm.entry_type === "player_character";
      const payload = {
        entry_type: createForm.entry_type,
        title: createForm.title.trim(),
        pronouns: showPronouns ? (createForm.pronouns.trim() || null) : null,
        body: createForm.body.trim(),
        gm_notes: createForm.gm_notes.trim() || null,
        player_private_notes: createForm.player_private_notes.trim() || null,
        sidebar_fields: createForm.entry_type === "player_character" ? buildSidebarFieldPayload(createForm.sidebar_fields) : [],
        timeline_events: createForm.entry_type === "player_character" ? buildTimelineEventPayload(createForm.timeline_events) : [],
        linked_session_id: createForm.linked_session_id || null,
      };
      const created = await createLoreEntry(campaignId, payload);
      setEntries((prev) => sortEntries([...prev, created]));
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
      gm_notes: entry.gm_notes ?? "",
      player_private_notes: entry.player_private_notes ?? "",
      linked_session_id: entry.linked_session_id ?? "",
      sidebar_fields: (entry.sidebar_fields ?? []).map(normaliseSidebarField),
      timeline_events: (entry.timeline_events ?? []).map(normaliseTimelineEvent),
    });
    setEditError(null);
  }

  async function handleSave(e) {
    e.preventDefault();
    setEditError(null);
    setSaving(true);
    try {
      const showPronouns = editForm.entry_type === "npc" || editForm.entry_type === "player_character";
      const payload = {
        entry_type: editForm.entry_type,
        title: editForm.title.trim(),
        pronouns: showPronouns ? (editForm.pronouns.trim() || null) : null,
        body: editForm.body.trim(),
        gm_notes: editForm.gm_notes.trim() || null,
        player_private_notes: editForm.player_private_notes.trim() || null,
        sidebar_fields: editForm.entry_type === "player_character" ? buildSidebarFieldPayload(editForm.sidebar_fields) : [],
        timeline_events: editForm.entry_type === "player_character" ? buildTimelineEventPayload(editForm.timeline_events) : [],
        linked_session_id: editForm.linked_session_id || null,
      };
      const updated = await updateLoreEntry(campaignId, editingId, payload);
      setEntries((prev) => sortEntries(prev.map((en) => (en.id === editingId ? updated : en))));
      setEditingId(null);
    } catch (err) {
      setEditError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(id) {
    if (!confirm("Delete this entry? This cannot be undone.")) return;
    try {
      await deleteLoreEntry(campaignId, id);
      setEntries((prev) => prev.filter((e) => e.id !== id));
      setRelationships((prev) => prev.filter((r) => r.from_entry_id !== id && r.to_entry_id !== id));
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
      gm_notes: "",
      linked_session_id: p.linked_session_id ?? "",
    });
    setProposalEditError(null);
  }

  async function handleSaveProposalEdit(e) {
    e.preventDefault();
    setProposalEditError(null);
    setSavingProposal(true);
    try {
      const showPronouns = proposalEditForm.entry_type === "npc" || proposalEditForm.entry_type === "player_character";
      const payload = {
        entry_type: proposalEditForm.entry_type,
        title: proposalEditForm.title.trim(),
        pronouns: showPronouns ? (proposalEditForm.pronouns.trim() || null) : null,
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
        setEntries((prev) => sortEntries(prev.map((e) => (e.id === approved.id ? approved : e))));
      } else {
        setEntries((prev) => sortEntries([...prev, approved]));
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
        pronouns: version.pronouns ?? null,
        body: version.body,
        gm_notes: version.gm_notes ?? null,
        player_private_notes: version.player_private_notes ?? null,
        sidebar_fields: version.sidebar_fields ?? [],
        timeline_events: version.timeline_events ?? [],
      });
      setEntries((prev) => sortEntries(prev.map((e) => (e.id === entryId ? updated : e))));
      setVersionsEntryId(null);
      setVersions([]);
    } catch (err) {
      alert(err.message);
    }
  }

  async function handleRegenerateSummary(entryId) {
    try {
      await regenerateLoreSummary(campaignId, entryId);
    } catch (err) {
      alert(err.message);
    }
  }

  // ── Loading / error states ──────────────────────────────────────────────────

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

  const isNpcView = activeType === "npc";
  const totalProposals = proposals.length + relProposals.length;

  // ── Render ──────────────────────────────────────────────────────────────────

  return (
    <div className="min-h-screen bg-white dark:bg-gray-950 text-gray-900 dark:text-white">

      {/* Header */}
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Link
            to={`/campaigns/${campaignId}`}
            className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition text-sm"
          >
            ← {campaign?.name ?? "Campaign"}
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <Link
            to={`/campaigns/${campaignId}/wiki`}
            className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition text-sm"
          >
            Wiki
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <span className="font-semibold">Entries</span>
          {activeType !== "all" && (
            <>
              <span className="text-gray-400 dark:text-gray-700">/</span>
              <span className="text-gray-600 dark:text-gray-400">{TYPE_LABELS[activeType] ?? activeType}</span>
            </>
          )}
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

      <div className="flex">

        {/* Sidebar */}
        <aside className="hidden md:flex flex-col w-52 shrink-0 border-r border-gray-200 dark:border-gray-800 min-h-[calc(100vh-61px)] py-6 px-3 gap-1">
          <p className="text-xs font-semibold text-gray-500 uppercase tracking-wider px-2 mb-2">Wiki</p>
          <Link
            to={`/campaigns/${campaignId}/wiki`}
            className="w-full flex items-center rounded-lg px-2 py-1.5 text-sm text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-white transition mb-1"
          >
            Campaign Story
          </Link>
          <p className="text-xs font-semibold text-gray-500 uppercase tracking-wider px-2 mb-2 mt-3">Categories</p>
          <SidebarLink
            label="All entries"
            count={entries.length}
            active={activeType === "all"}
            onClick={() => setActiveType("all")}
          />
          {LORE_TYPES.filter((t) => countsByType[t] > 0).map((t) => (
            <SidebarLink
              key={t}
              label={TYPE_LABELS[t]}
              count={countsByType[t] ?? 0}
              active={activeType === t}
              onClick={() => setActiveType(t)}
              colour={TYPE_COLOURS[t]}
            />
          ))}
          {isGm && totalProposals > 0 && (
            <div className="mt-4 px-2">
              <span className="inline-flex items-center gap-1 text-xs text-amber-400">
                <span className="rounded-full bg-amber-600 px-1.5 py-0.5 text-white font-medium">{totalProposals}</span>
                pending proposals
              </span>
            </div>
          )}
        </aside>

        {/* Main content */}
        <main className="flex-1 min-w-0 px-6 py-8 space-y-6 max-w-3xl">

          {/* Search */}
          <input
            type="search"
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            placeholder={canSearchPrivateNotes ? "Search titles, content, and your private notes…" : "Search titles and content…"}
            className="w-full rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-3 py-2 text-sm text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />

          {/* Mobile type pills */}
          <div className="flex md:hidden flex-wrap gap-2">
            {["all", ...LORE_TYPES].map((t) => (
              <button
                key={t}
                onClick={() => setActiveType(t)}
                className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                  activeType === t
                    ? "border-indigo-600 bg-indigo-600 text-white"
                    : "border-gray-300 dark:border-gray-700 text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500"
                }`}
              >
                {t === "all" ? "All" : TYPE_LABELS[t]}
                {t !== "all" && countsByType[t] > 0 && (
                  <span className="ml-1 text-gray-500">({countsByType[t]})</span>
                )}
              </button>
            ))}
          </div>

          {/* Create form */}
          {isGm && showCreate && (
            <div className="rounded-xl border border-indigo-800 bg-gray-50 dark:bg-gray-900 p-5">
              <h2 className="font-semibold mb-4">New lore entry</h2>
              <EntryForm
                form={createForm}
                setForm={setCreateForm}
                onSubmit={handleCreate}
                onCancel={() => { setShowCreate(false); setCreateForm(BLANK_FORM); }}
                error={createError}
                submitting={creating}
                submitLabel="Create"
                showGmNotes={isGm}
                showPrivateNotes={isGm}
                entries={entries}
                sessions={sessions}
                milestones={milestones}
              />
            </div>
          )}

          {/* Bot entry proposals (GM only) */}
          {isGm && proposals.length > 0 && (
            <div className="rounded-xl border border-amber-700 bg-amber-950/30 p-5">
              <h2 className="font-semibold mb-1 text-amber-300">
                Entry Proposals
                <span className="ml-2 rounded-full bg-amber-600 px-2 py-0.5 text-xs text-white">
                  {proposals.length}
                </span>
              </h2>
              <p className="text-xs text-amber-500 mb-4">
                AI-suggested entries from session summaries. Approve to add to the wiki, or discard to remove.
              </p>
              <div className="space-y-3">
                {proposals.map((p) => (
                  <div key={p.id} className="rounded-lg border border-amber-800 bg-gray-900 p-4">
                    {editingProposalId === p.id ? (
                      <EntryForm
                        form={proposalEditForm}
                        setForm={setProposalEditForm}
                        onSubmit={handleSaveProposalEdit}
                        onCancel={() => setEditingProposalId(null)}
                        error={proposalEditError}
                        submitting={savingProposal}
                        submitLabel="Save"
                        showGmNotes={false}
                        showPrivateNotes={false}
                        entries={entries}
                        sessions={sessions}
                        milestones={milestones}
                      />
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
                          {p.pronouns && <span className="text-xs text-gray-500">({p.pronouns})</span>}
                        </div>
                        <p className="text-sm text-gray-300 whitespace-pre-wrap mb-3">{p.body}</p>
                        <div className="flex gap-3">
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
            <div className="rounded-xl border border-violet-700 bg-violet-950/20 p-5">
              <h2 className="font-semibold mb-1 text-violet-300">
                Relationship Proposals
                <span className="ml-2 rounded-full bg-violet-600 px-2 py-0.5 text-xs text-white">
                  {relProposals.length}
                </span>
              </h2>
              <p className="text-xs text-violet-400 mb-4">
                AI-suggested connections between wiki entries. Approve to add, or discard.
              </p>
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

          {/* NPC tracker view */}
          {isNpcView && filtered.length > 0 ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {filtered.map((entry) =>
                editingId === entry.id ? (
                  <div key={entry.id} className="rounded-xl border border-indigo-800 bg-gray-50 dark:bg-gray-900 p-4 col-span-full">
                    <EntryForm
                      form={editForm}
                      setForm={setEditForm}
                      onSubmit={handleSave}
                      onCancel={() => setEditingId(null)}
                      error={editError}
                      submitting={saving}
                      submitLabel="Save"
                      showGmNotes={isGm}
                      showPrivateNotes={entry.can_view_private_notes}
                      entries={entries}
                      sessions={sessions}
                      milestones={milestones}
                    />
                  </div>
                ) : (
                  <NpcCard
                    key={entry.id}
                    entry={entry}
                    canEdit={isGm || entry.can_edit}
                    canDelete={isGm}
                    onEdit={startEdit}
                    onDelete={handleDelete}
                    onExpand={toggleExpand}
                    expanded={expandedIds.has(entry.id)}
                    campaignId={campaignId}
                  />
                )
              )}
            </div>
          ) : filtered.length === 0 ? (
            <p className="text-sm text-gray-500">
              {entries.length === 0
                ? isGm
                  ? 'No lore entries yet. Use "+ New entry" to add the first one.'
                  : "No lore entries yet."
                : searchLower
                ? `No entries match "${searchTerm}".`
                : "No entries in this category."}
            </p>
          ) : (
            /* Standard entry list */
            <div className="space-y-3">
              {filtered.map((entry) => {
                const entryRels = relationsForEntry(entry.id);
                return (
                  <div
                    key={entry.id}
                    className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 overflow-hidden"
                  >
                    {editingId === entry.id ? (
                      <div className="p-5">
                        <EntryForm
                          form={editForm}
                          setForm={setEditForm}
                          onSubmit={handleSave}
                          onCancel={() => setEditingId(null)}
                          error={editError}
                          submitting={saving}
                          submitLabel="Save"
                          showGmNotes={isGm}
                          showPrivateNotes={entry.can_view_private_notes}
                          entries={entries}
                          sessions={sessions}
                          milestones={milestones}
                        />
                      </div>
                    ) : (
                      <>
                        <div className="w-full flex items-center gap-3 px-5 py-4">
                          <Link
                            to={`/campaigns/${campaignId}/wiki/${entry.id}`}
                            className="flex items-center gap-3 flex-1 min-w-0 hover:text-indigo-400 transition"
                          >
                            <TypeBadge type={entry.entry_type} />
                            <span className="flex-1 font-medium truncate">{entry.title}</span>
                          </Link>
                          {(entry.entry_type === "npc" || entry.entry_type === "player_character") && entry.pronouns && (
                            <span className="text-xs text-gray-500 font-normal shrink-0">({entry.pronouns})</span>
                          )}
                          {entry.session_appearance_ids?.length > 0 && (
                            <span className="text-xs text-gray-600 font-normal shrink-0">
                              {entry.session_appearance_ids.length} session{entry.session_appearance_ids.length !== 1 ? "s" : ""}
                            </span>
                          )}
                          {entryRels.length > 0 && (
                            <span className="text-xs text-violet-500 font-normal shrink-0">
                              {entryRels.length} link{entryRels.length !== 1 ? "s" : ""}
                            </span>
                          )}
                          <button
                            onClick={() => toggleExpand(entry.id)}
                            className="text-gray-500 dark:text-gray-600 text-sm hover:text-gray-300 transition shrink-0 px-1"
                            title={expandedIds.has(entry.id) ? "Collapse" : "Quick preview"}
                          >
                            {expandedIds.has(entry.id) ? "▲" : "▼"}
                          </button>
                        </div>

                        {expandedIds.has(entry.id) && (
                          <div className="border-t border-gray-200 dark:border-gray-800 px-5 pb-5 pt-4 space-y-4">
                            {/* Summary (if available) */}
                            {entry.summary && (
                              <p className="text-sm text-gray-500 dark:text-gray-400 italic">{entry.summary}</p>
                            )}

                            {entry.aliases?.length > 0 && (
                              <p className="text-xs text-gray-500 dark:text-gray-400">
                                Also known as: {entry.aliases.map((alias) => alias.alias).join(", ")}
                              </p>
                            )}

                            {entry.entry_type === "player_character" && entry.sidebar_fields?.length > 0 && (
                              <div className="rounded-lg border border-gray-200 dark:border-gray-800 bg-white/70 dark:bg-gray-950/40 px-4 py-3">
                                <p className="text-xs font-medium text-gray-500 uppercase tracking-wide mb-2">Sidebar</p>
                                <div className="space-y-1">
                                  {entry.sidebar_fields.map((field) => (
                                    <p key={field.id} className="text-sm text-gray-700 dark:text-gray-300">
                                      <span className="font-medium">{field.label}:</span> {field.value}
                                    </p>
                                  ))}
                                </div>
                              </div>
                            )}

                            {/* Public body */}
                            <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{entry.body}</p>

                            {entry.entry_type === "player_character" && entry.timeline_events?.length > 0 && (
                              <div className="space-y-2">
                                <p className="text-xs font-medium text-gray-500 uppercase tracking-wide">Timeline</p>
                                {entry.timeline_events.map((event) => (
                                  <div key={event.id} className="rounded-lg border border-gray-200 dark:border-gray-800 px-3 py-2">
                                    <p className="text-sm font-medium text-gray-800 dark:text-gray-100">{event.title}</p>
                                    {event.details && (
                                      <p className="mt-1 text-sm text-gray-600 dark:text-gray-400 whitespace-pre-wrap">{event.details}</p>
                                    )}
                                  </div>
                                ))}
                              </div>
                            )}

                            {/* Relationships */}
                            {(entryRels.length > 0 || (entry.can_edit_relationships && addingRelForId === entry.id)) && (
                              <div className="space-y-2">
                                <p className="text-xs font-medium text-gray-500 uppercase tracking-wide">Relationships</p>
                                {entryRels.length > 0 && (
                                  <div className="flex flex-wrap gap-2">
                                    {entryRels.map(({ rel, label, targetId }) => {
                                      const target = entryById[targetId];
                                      return (
                                        <RelChip
                                          key={`${rel.id}-${targetId}`}
                                          label={label}
                                          targetTitle={target?.title ?? targetId}
                                          targetType={target?.entry_type ?? "concept"}
                                          isGm={entry.can_edit_relationships}
                                          onDelete={() => handleDeleteRelationship(rel.id)}
                                        />
                                      );
                                    })}
                                  </div>
                                )}
                                {entry.can_edit_relationships && addingRelForId === entry.id && (
                                  <form onSubmit={handleAddRelationship} className="rounded-lg border border-violet-800 bg-violet-950/20 p-3 space-y-2 mt-2">
                                    <div className="flex gap-2 flex-wrap">
                                      <div className="flex-[2] min-w-32">
                                        <label className="block text-xs text-gray-500 mb-1">Target entry</label>
                                        <select
                                          required
                                          value={relForm.to_entry_id}
                                          onChange={(e) => setRelForm((f) => ({ ...f, to_entry_id: e.target.value }))}
                                          className="w-full rounded border border-gray-700 bg-gray-800 px-2 py-1.5 text-sm"
                                        >
                                          <option value="">Select entry…</option>
                                          {entries
                                            .filter((e) => e.id !== entry.id)
                                            .sort((a, b) => a.title.localeCompare(b.title))
                                            .map((e) => (
                                              <option key={e.id} value={e.id}>{e.title} ({TYPE_LABELS[e.entry_type] ?? e.entry_type})</option>
                                            ))}
                                        </select>
                                      </div>
                                      <div className="flex-1 min-w-28">
                                        <label className="block text-xs text-gray-500 mb-1">Label (e.g. "member of")</label>
                                        <input
                                          required
                                          type="text"
                                          value={relForm.relation_label}
                                          onChange={(e) => setRelForm((f) => ({ ...f, relation_label: e.target.value }))}
                                          className="w-full rounded border border-gray-700 bg-gray-800 px-2 py-1.5 text-sm"
                                          placeholder="member of"
                                        />
                                      </div>
                                      <div className="flex-1 min-w-28">
                                        <label className="block text-xs text-gray-500 mb-1">Inverse (e.g. "has member")</label>
                                        <input
                                          type="text"
                                          value={relForm.inverse_label}
                                          onChange={(e) => setRelForm((f) => ({ ...f, inverse_label: e.target.value }))}
                                          className="w-full rounded border border-gray-700 bg-gray-800 px-2 py-1.5 text-sm"
                                          placeholder="has member (optional)"
                                        />
                                      </div>
                                    </div>
                                    {relFormError && <p className="text-xs text-red-400">{relFormError}</p>}
                                    <div className="flex gap-2 justify-end">
                                      <button type="button" onClick={() => { setAddingRelForId(null); setRelForm(BLANK_REL_FORM); setRelFormError(null); }} className="rounded border border-gray-700 px-2.5 py-1 text-xs hover:bg-gray-800 transition">Cancel</button>
                                      <button type="submit" disabled={!!submittingRel} className="rounded bg-violet-600 hover:bg-violet-500 disabled:opacity-50 px-2.5 py-1 text-xs font-medium transition">Add</button>
                                    </div>
                                  </form>
                                )}
                              </div>
                            )}

                            {/* GM notes (private) */}
                            {isGm && entry.gm_notes && (
                              <div className="rounded-lg border border-red-900/60 bg-red-950/20 px-4 py-3">
                                <p className="text-xs font-medium text-red-400 mb-1">🔒 GM notes</p>
                                <p className="text-sm text-gray-300 whitespace-pre-wrap">{entry.gm_notes}</p>
                              </div>
                            )}

                            {entry.can_view_private_notes && entry.player_private_notes && (
                              <div className="rounded-lg border border-amber-900/60 bg-amber-950/20 px-4 py-3">
                                <p className="text-xs font-medium text-amber-300 mb-1">Private character notes</p>
                                <p className="text-sm text-gray-300 whitespace-pre-wrap">{entry.player_private_notes}</p>
                              </div>
                            )}

                            {/* Editor controls */}
                            {(isGm || entry.can_edit) && (
                              <>
                                <div className="flex flex-wrap gap-3">
                                  <button onClick={() => startEdit(entry)} className="text-xs text-indigo-400 hover:text-indigo-300 transition">Edit</button>
                                  {entry.can_edit_relationships && (
                                    <button
                                      onClick={() => {
                                        setAddingRelForId(addingRelForId === entry.id ? null : entry.id);
                                        setRelForm(BLANK_REL_FORM);
                                        setRelFormError(null);
                                      }}
                                      className="text-xs text-violet-400 hover:text-violet-300 transition"
                                    >
                                      {addingRelForId === entry.id ? "Cancel relationship" : "+ Relationship"}
                                    </button>
                                  )}
                                  {isGm && (
                                    <>
                                      <button onClick={() => handleToggleVersions(entry.id)} className="text-xs text-gray-500 hover:text-gray-300 transition">
                                        {versionsEntryId === entry.id ? "Hide history" : "History"}
                                      </button>
                                      <button onClick={() => handleRegenerateSummary(entry.id)} className="text-xs text-gray-500 hover:text-gray-300 transition">
                                        Regenerate summary
                                      </button>
                                      <button onClick={() => handleDelete(entry.id)} className="text-xs text-red-500 hover:text-red-400 transition">Delete</button>
                                    </>
                                  )}
                                </div>

                                {/* Version history */}
                                {isGm && versionsEntryId === entry.id && (
                                  <div className="border-t border-gray-200 dark:border-gray-800 pt-3">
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
                                              <button onClick={() => handleRestoreVersion(entry.id, v)} className="text-xs text-indigo-400 hover:text-indigo-300 transition">Restore</button>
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
                );
              })}
            </div>
          )}
        </main>
      </div>
    </div>
  );
}

function SidebarLink({ label, count, active, onClick, colour }) {
  return (
    <button
      onClick={onClick}
      className={`w-full flex items-center justify-between rounded-lg px-2 py-1.5 text-sm transition ${
        active
          ? "bg-indigo-600 text-white"
          : "text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-white"
      }`}
    >
      <span>{label}</span>
      <span className={`text-xs ${active ? "text-indigo-200" : "text-gray-500"}`}>{count}</span>
    </button>
  );
}
