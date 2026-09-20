/**
 * CampaignDetail — detail page for a single campaign.
 *
 * Two-column layout on large screens (single column on mobile):
 *   Left  — campaign info + members, tabbed sessions, tabbed journal/wiki
 *   Right — milestone timeline
 */

import React, { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";
import { HIGHLIGHTS, PREP, SUGGESTED_WIKI_UPDATES, WIKI } from "../vocabulary.js";
import {
  ENTRY_TYPE_LABELS as LORE_TYPE_LABELS,
  ENTRY_TYPE_COLOURS as LORE_TYPE_COLOURS,
} from "../entryTypes.js";
import {
  activateCharacter,
  addMember,
  assignUnlinkedMember,
  searchNonMembers,
  searchSessionMemory,
  startLoreDraft,
  archiveCampaign,
  createCharacter,
  createMilestone,
  deleteCampaign,
  deleteCharacter,
  deleteMilestone,
  eraseMemberRecordings,
  exportCampaign,
  fetchCampaign,
  fetchCampaignNotes,
  fetchConvertStatsQueue,
  fetchLoreEntries,
  fetchLoreProposals,
  fetchRelationshipProposals,
  fetchMembers,
  fetchOwnershipOffer,
  fetchTranscriptionLanguages,
  fetchMilestones,
  fetchUnlinkedMembers,
  leaveCampaign,
  removeMember,
  restoreCampaign,
  setMemberRole,
  testCampaignDiscord,
  updateCampaign,
  updateCharacter,
  updateMilestone,
} from "../api/campaigns.js";
import { completeSession, createSession, fetchMyNotes, fetchSessionsPage, uncancelSession, uncompleteSession, upsertMyNote } from "../api/sessions.js";
import { fetchCampaignAvailability } from "../api/availability.js";
import { createSeries } from "../api/series.js";
import { fetchInstanceSettings } from "../api/users.js";
import { fetchGameSystems } from "../api/gameSystems.js";
import DateTimePicker from "../components/DateTimePicker.jsx";
import SeriesManager from "../components/SeriesManager.jsx";
import LootLedger from "../components/LootLedger.jsx";
import QuestLog from "../components/QuestLog.jsx";
import TitleSuggestions from "../components/TitleSuggestions.jsx";
import GameSystemSelect from "../components/GameSystemSelect.jsx";
import CampaignAiSettings from "../components/CampaignAiSettings.jsx";
import ContentPacks from "../components/ContentPacks.jsx";
import FirstRunChecklist from "../components/FirstRunChecklist.jsx";
import InvitePanel from "../components/InvitePanel.jsx";
import { OwnershipNotices, TransferOwnership } from "../components/CampaignOwnership.jsx";
import { approveJoinRequest, declineJoinRequest, listJoinRequests } from "../api/invites.js";
import {
  formatSessionTime,
  formatZoned,
  formatFloatingDate,
  floatingDateToUtcIso,
  utcIsoToDateInput,
  zonedNaiveToUtcIso,
} from "../utils/datetime.js";

// ── Constants ─────────────────────────────────────────────────────────────────

const COMMON_TIMEZONES = [
  "UTC","America/New_York","America/Chicago","America/Denver","America/Los_Angeles",
  "America/Toronto","America/Sao_Paulo","Europe/London","Europe/Dublin","Europe/Paris",
  "Europe/Berlin","Europe/Amsterdam","Europe/Moscow","Asia/Dubai","Asia/Kolkata",
  "Asia/Singapore","Asia/Shanghai","Asia/Tokyo","Australia/Sydney","Pacific/Auckland",
];

// The full IANA zone list when the runtime supports it (#95); every value is a
// valid zone, so offering the whole list is its own validation. Falls back to
// the curated set on older engines.
const ALL_TIMEZONES =
  typeof Intl.supportedValuesOf === "function"
    ? Intl.supportedValuesOf("timeZone")
    : COMMON_TIMEZONES;

const STATUS_CLASSES = {
  proposed:    "bg-blue-900/50 text-blue-300",
  confirmed:   "bg-green-900/50 text-green-300",
  in_progress: "bg-amber-900/50 text-amber-300",
  completed:   "bg-gray-800 text-gray-400",
  cancelled:   "bg-red-900/40 text-red-400",
};

const MODE_LABELS = {
  vote: "Pending vote",
  direct: "Direct",
  tentative: "Tentative",
};

// Series weekday: 0=Monday .. 6=Sunday (matches the backend contract).
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const CADENCE_OPTIONS = [
  { value: "weekly", label: "Weekly" },
  { value: "biweekly", label: "Every other week" },
  { value: "monthly_by_weekday", label: "Monthly (same weekday)" },
];

const UNITS = ["minutes", "hours", "days"];
const UNIT_MULTIPLIER = { minutes: 1, hours: 60, days: 1440 };
const MAX_REMINDERS = 4;

/**
 * Shown when the suggestions read fails, so "we could not ask" never renders
 * as "there is nothing" (#375). The same sentence appears on CampaignStoryline.
 */
const PROPOSALS_ERROR = "Couldn't load suggested wiki updates.";

const MILESTONE_ICONS = [
  { key: "star",      emoji: "⭐", label: "Achievement" },
  { key: "skull",     emoji: "💀", label: "Death" },
  { key: "pin",       emoji: "📍", label: "Location" },
  { key: "sword",     emoji: "⚔️", label: "Combat" },
  { key: "scroll",    emoji: "📜", label: "Story" },
  { key: "crown",     emoji: "👑", label: "Power" },
  { key: "lightning", emoji: "⚡", label: "Event" },
  { key: "dice",      emoji: "🎲", label: "Twist" },
];
const MILESTONE_ICON_MAP = Object.fromEntries(MILESTONE_ICONS.map((i) => [i.key, i.emoji]));

// ── Helpers ───────────────────────────────────────────────────────────────────

function minutesToReminder(minutes) {
  if (minutes % 1440 === 0) return { value: minutes / 1440, unit: "days" };
  if (minutes % 60 === 0)   return { value: minutes / 60,   unit: "hours" };
  return { value: minutes, unit: "minutes" };
}

function remindersToMinutes(rows) {
  return rows
    .map((r) => Math.round(Number(r.value) * UNIT_MULTIPLIER[r.unit]))
    .filter((n) => n > 0)
    .sort((a, b) => b - a);
}

/** Session time in the campaign zone, with a zone label (#95). */
function fmt(iso, timeZone) {
  return formatSessionTime(iso, timeZone);
}

/** Session date in the campaign zone (date only, no label). */
function fmtDate(iso, timeZone) {
  if (!iso) return null;
  return formatZoned(iso, timeZone, {
    month: "short", day: "numeric", year: "numeric",
  });
}

function renderSearchSnippet(snippet) {
  const parts = String(snippet ?? "").split(/(@@QB_HIT_START@@|@@QB_HIT_END@@)/g);
  let highlighted = false;
  return parts.map((part, index) => {
    if (part === "@@QB_HIT_START@@") {
      highlighted = true;
      return null;
    }
    if (part === "@@QB_HIT_END@@") {
      highlighted = false;
      return null;
    }
    if (!part) return null;
    return highlighted ? (
      <mark key={index} className="rounded bg-amber-300 px-0.5 text-gray-950">
        {part}
      </mark>
    ) : (
      <React.Fragment key={index}>{part}</React.Fragment>
    );
  });
}

function normaliseCharacterTitle(value) {
  return (value ?? "").trim().toLocaleLowerCase();
}

/**
 * Find a registry game system whose short_name/name/aliases match `text`
 * case-insensitively (#135 suggested-match nudge). Returns null on no match
 * or empty text — never mutates anything, purely a lookup for the banner.
 */
function findGameSystemMatch(systems, text) {
  const needle = (text ?? "").trim().toLocaleLowerCase();
  if (!needle) return null;
  return (
    (systems ?? []).find((s) => {
      if ((s.short_name ?? "").trim().toLocaleLowerCase() === needle) return true;
      if ((s.name ?? "").trim().toLocaleLowerCase() === needle) return true;
      return (s.aliases ?? []).some((alias) => alias.trim().toLocaleLowerCase() === needle);
    }) ?? null
  );
}

function TabBtn({ active, onClick, children }) {
  return (
    <button
      onClick={onClick}
      className={`px-4 py-2 text-sm font-medium border-b-2 transition ${
        active
          ? "border-indigo-500 text-gray-900 dark:text-white"
          : "border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300"
      }`}
    >
      {children}
    </button>
  );
}

function TabLink({ to, children }) {
  return (
    <Link
      to={to}
      className="px-4 py-2 text-sm font-medium border-b-2 border-transparent text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 transition"
    >
      {children}
    </Link>
  );
}

function LoreTypeBadge({ type }) {
  return (
    <span className={`inline-block rounded border px-2 py-0.5 text-xs font-medium ${LORE_TYPE_COLOURS[type] ?? LORE_TYPE_COLOURS.other}`}>
      {LORE_TYPE_LABELS[type] ?? type}
    </span>
  );
}

/**
 * A "test this one field" button and the verdict beside it (#369).
 *
 * One per Discord route — webhook, bot channel — because they are unrelated
 * paths that break for unrelated reasons. `result` is the backend's real answer
 * (`{ok}` / `{ok:false, error}`), which now means something: the backend waits
 * for the bot to post before replying, instead of reporting success on having
 * queued the attempt.
 */
function DiscordTestRow({ label, busy, disabled, result, onTest }) {
  return (
    <div className="mt-2 flex items-center gap-3 flex-wrap">
      <button
        type="button"
        onClick={onTest}
        disabled={disabled}
        className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500 disabled:opacity-50 transition"
      >
        {busy ? "Sending…" : label}
      </button>
      {result && !busy && (
        result.ok ? (
          <span className="flex items-center gap-1.5 text-xs text-green-600 dark:text-green-400">
            <span className="inline-block h-2 w-2 rounded-full bg-green-500" />
            Message sent
          </span>
        ) : (
          <span className="flex items-start gap-1.5 text-xs text-red-600 dark:text-red-400">
            <span className="mt-1 inline-block h-2 w-2 shrink-0 rounded-full bg-red-500" />
            {result.error ?? "Failed"}
          </span>
        )
      )}
    </div>
  );
}

// ── Component ─────────────────────────────────────────────────────────────────

export default function CampaignDetail() {
  const { id } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();

  // ── Core data ──────────────────────────────────────────────────────────────
  const [campaign, setCampaign]   = useState(null);
  const [members, setMembers]     = useState([]);
  const [unlinkedMembers, setUnlinkedMembers] = useState([]);
  const [showAddMember, setShowAddMember] = useState(false);
  const [addMemberQuery, setAddMemberQuery] = useState("");
  const [addMemberResults, setAddMemberResults] = useState([]);
  const [addMemberLoading, setAddMemberLoading] = useState(false);
  const [assigningStubId, setAssigningStubId] = useState(null);
  const [stubAssignQuery, setStubAssignQuery] = useState("");
  const [stubAssignResults, setStubAssignResults] = useState([]);
  const [stubAssignLoading, setStubAssignLoading] = useState(false);
  const [stubAssignSaving, setStubAssignSaving] = useState(false);
  const [sessions, setSessions]   = useState([]);
  const [sessionsTotal, setSessionsTotal] = useState(0);
  const [loadingMoreSessions, setLoadingMoreSessions] = useState(false);
  const [milestones, setMilestones] = useState([]);
  const [notes, setNotes]         = useState([]);
  const [loreEntries, setLoreEntries] = useState([]);
  const [loading, setLoading]     = useState(true);
  const [error, setError]         = useState(null);
  const [actionError, setActionError] = useState(null);

  const isGm = members.some((m) => m.user_id === user?.id && m.role === "gm");
  // Ownership (#644) is a property of the campaign, not a role: the owner may
  // be a player. It gates the campaign-level decisions — roles, archive,
  // delete, transfer — and grants no GM content, so nothing that reads
  // `isGm` for content should ever read this as well.
  const isOwner = Boolean(campaign?.is_owner);
  const ownerId = campaign?.owner?.id ?? null;
  // "GM or owner", the backend's `can_manage_membership`: invites, the
  // approval toggle, join requests, adding a member by name.
  const canManageMembership = isGm || isOwner;
  // Read from the member list once it has loaded, so a role change on this
  // page moves the no-GM banner without another round trip.
  const hasGm = members.length > 0
    ? members.some((m) => m.role === "gm")
    : campaign?.has_gm !== false;
  const [ownershipOffer, setOwnershipOffer] = useState(null);
  const [roleBusyFor, setRoleBusyFor] = useState(null);
  // Members by id, so the content-pack panel can name whoever imported a pack:
  // the pack API returns `imported_by` as a bare uuid (#553).
  const memberNames = Object.fromEntries(
    members.map((m) => [m.user_id, m.display_name]),
  );
  const [aiOverridesAllowed, setAiOverridesAllowed] = useState(false);

  // ── UI state ───────────────────────────────────────────────────────────────
  const [sessionTab, setSessionTab]   = useState("upcoming"); // upcoming | completed | cancelled
  const [showInvite, setShowInvite]   = useState(false);
  // The first-run checklist deep-links into controls that live inside collapsed
  // forms further down the page (#387) — a checklist item that only scrolls you
  // near the thing has the same problem the checklist exists to fix.
  const inviteSectionRef  = useRef(null);
  const timezoneSelectRef = useRef(null);
  const newSessionRef     = useRef(null);

  // ── Campaign edit ──────────────────────────────────────────────────────────
  const [editing, setEditing]   = useState(false);
  const [editForm, setEditForm] = useState({});
  const [transcriptionLanguages, setTranscriptionLanguages] = useState([]);
  const [editError, setEditError] = useState(null);
  const [saving, setSaving]     = useState(false);
  // Per-field Discord test results (#369): { channel: {ok, error}, webhook: … }.
  // Keyed by target because the channel ID and the webhook URL are independent
  // routes to Discord — one working says nothing about the other.
  const [testNotifyStatus, setTestNotifyStatus] = useState({});
  const [testNotifying, setTestNotifying]       = useState(null);
  const channelIdInputRef = useRef(null);
  const [exportingCampaign, setExportingCampaign] = useState(false);
  const [archiveBusy, setArchiveBusy] = useState(false);

  // ── Delete a campaign (#405) ──────────────────────────────────────────────
  // A typed name rather than a native confirm(), matching the erase-member
  // modal below. The old dialog was one reflexive click away from destroying
  // every session, transcript and wiki entry the group had.
  const [deleteModalOpen, setDeleteModalOpen] = useState(false);
  const [deleteConfirmText, setDeleteConfirmText] = useState("");
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteError, setDeleteError] = useState(null);

  // ── Game system registry + suggested-match nudge (#135) ────────────────────
  const [gameSystems, setGameSystems] = useState([]);
  const [gameSystemsLoading, setGameSystemsLoading] = useState(true);
  const [nudgeDismissed, setNudgeDismissed] = useState(() => {
    try {
      return localStorage.getItem(`qb:gameSystemNudgeDismissed:${id}`) === "1";
    } catch {
      return false;
    }
  });
  const [nudgeSaving, setNudgeSaving] = useState(false);
  const [nudgeError, setNudgeError]   = useState(null);

  // ── Stat conversion wizard (#145) — step 2, after linking a system ─────────
  const [convertQueue, setConvertQueue]           = useState(null); // null until first load
  const [convertQueueLoading, setConvertQueueLoading] = useState(false);
  const [convertQueueError, setConvertQueueError] = useState(null);
  const [convertStartingId, setConvertStartingId] = useState(null); // entry id being started

  // ── Member / characters (#330 — a member may run more than one) ────────────
  // One shared add/edit form, used for both self-service and GM-on-behalf-of
  // edits: `{ userId, characterId }` identifies whose form is open and
  // whether it's editing an existing character (`characterId` set) or
  // creating a new one (`characterId` null). Only one can be open at a time.
  const [characterFormFor, setCharacterFormFor]   = useState(null);
  // `heard_as` is a comma-separated string in the form and a list on the wire
  // (#579): a GM fixing what the transcriber calls their character is typing a
  // short list, and one text box is a better fit for that than a tag editor.
  const [characterForm, setCharacterForm]         = useState({
    name: "", pronouns: "", sheet_url: "", sheet_notes: "", heard_as: "", lore_entry_id: "",
  });
  const [savingCharacter, setSavingCharacter]     = useState(false);
  const [characterFormError, setCharacterFormError] = useState(null);
  const [activatingCharacterId, setActivatingCharacterId] = useState(null);
  const [deletingCharacterId, setDeletingCharacterId]     = useState(null);
  // People waiting for approval (#643). Fetched for anyone who may manage
  // membership — the GM or, since #644, the owner even as a player.
  const [joinRequests, setJoinRequests] = useState([]);
  const [joinRequestBusy, setJoinRequestBusy] = useState(null);

  // ── Erase member recordings (#118) ─────────────────────────────────────────
  const [eraseTarget, setEraseTarget]               = useState(null); // member obj or null
  const [eraseConfirmText, setEraseConfirmText]     = useState("");
  const [eraseRegenerate, setEraseRegenerate]       = useState(false);
  const [eraseSaving, setEraseSaving]               = useState(false);
  const [eraseError, setEraseError]                 = useState(null);
  const [eraseSuccess, setEraseSuccess]             = useState(null);

  // ── Merge cancelled session notes ──────────────────────────────────────────
  const [mergeSource, setMergeSource]       = useState(null);  // cancelled session obj
  const [mergeContent, setMergeContent]     = useState("");    // editable note text
  const [mergeTargetId, setMergeTargetId]   = useState("");    // target session id
  const [mergeLoading, setMergeLoading]     = useState(false);
  const [mergeSaving, setMergeSaving]       = useState(false);
  const [mergeError, setMergeError]         = useState(null);

  // ── Sessions ───────────────────────────────────────────────────────────────
  const [showNewSession, setShowNewSession] = useState(false);
  const [sessionForm, setSessionForm] = useState({
    title: "", description: "", scheduling_mode: "vote", times: ["", ""],
  });
  const [sessionError, setSessionError]     = useState(null);
  const [creatingSession, setCreatingSession] = useState(false);
  // Per-proposed-time availability conflict hints (#104): index -> [{ user_id, display_name }]
  const [sessionTimeConflicts, setSessionTimeConflicts] = useState({});
  const sessionTimeCount = sessionForm.scheduling_mode === "vote" ? sessionForm.times.length : 1;
  const [makeRecurring, setMakeRecurring] = useState(false);
  const [seriesForm, setSeriesForm] = useState({
    cadence: "weekly",
    weekday: 0,
    time_of_day: "",
    start_date: "",
    endMode: "open", // open | until | count
    until_date: "",
    count: 1,
    default_duration_minutes: 180,
  });
  const [seriesSuccess, setSeriesSuccess] = useState(null);
  const [sessionSearchQuery, setSessionSearchQuery] = useState("");
  const [sessionSearchResults, setSessionSearchResults] = useState([]);
  const [sessionSearchLoading, setSessionSearchLoading] = useState(false);
  const [sessionSearchError, setSessionSearchError] = useState(null);
  const [sessionSearchHasRun, setSessionSearchHasRun] = useState(false);
  const [includeTranscriptSearch, setIncludeTranscriptSearch] = useState(false);

  // ── Milestones ─────────────────────────────────────────────────────────────
  const [showNewMilestone, setShowNewMilestone] = useState(false);
  const [milestoneForm, setMilestoneForm]       = useState({ title: "", description: "", session_id: "", milestone_date: "", icon: "" });
  const [editingMilestone, setEditingMilestone] = useState(null);
  const [editMilestoneForm, setEditMilestoneForm] = useState({});
  const [milestoneError, setMilestoneError]     = useState(null);
  const [savingMilestone, setSavingMilestone]   = useState(false);

  // ── Lore entries ───────────────────────────────────────────────────────────
  // Only the counts live here (#375). Reviewing a suggestion happens on the
  // wiki's proposals page, which is the one place that shows the whole queue:
  // this page used to carry a second, partial copy of it that omitted
  // relationship suggestions and cut every body off at three lines.
  const [loreProposals, setLoreProposals]     = useState([]);
  const [relProposals, setRelProposals]       = useState([]);
  const [proposalsError, setProposalsError]   = useState(null);

  // ── Data fetching ──────────────────────────────────────────────────────────
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    Promise.all([
      fetchCampaign(id, { signal }),
      fetchMembers(id, { signal }),
      fetchSessionsPage(id, {}, { signal }),
      fetchMilestones(id, { signal }),
      fetchCampaignNotes(id, { signal }),
      fetchLoreEntries(id, {}, { signal }),
    ])
      .then(([c, m, s, ms, n, le]) => {
        setCampaign(c);
        setMembers(m);
        setSessions(s.items);
        setSessionsTotal(s.total);
        setMilestones(ms ?? []);
        setNotes(n ?? []);
        setLoreEntries(le ?? []);
        setEditForm({
          name: c.name,
          game_system: c.game_system ?? "",
          game_system_id: c.game_system_ref?.id ?? "",
          description: c.description ?? "",
          discord_webhook_url: c.discord_webhook_url ?? "",
          guild_id: c.guild_id ?? "",
          notification_channel_id: c.notification_channel_id ?? "",
          timezone: c.timezone ?? "",
          reminders: (c.reminder_offsets_minutes ?? []).map(minutesToReminder),
          vote_notification_mode: c.vote_notification_mode ?? "",
          vote_auto_close_hours: c.vote_auto_close_hours ?? "",
          quorum_min_players: c.quorum_min_players ?? "",
          recap_email_enabled: c.recap_email_enabled ?? false,
          journal_entry_enabled: c.journal_entry_enabled ?? false,
          narrative_style: c.narrative_style ?? "",
          transcription_language: c.transcription_language ?? "",
          players_can_add_loot: c.players_can_add_loot ?? false,
          highlights_max_quotes: c.highlights_max_quotes ?? 5,
          highlights_in_discord: c.highlights_in_discord ?? true,
          attendance_autofill: c.attendance_autofill ?? "propose",
          recap_in_reminder: c.recap_in_reminder ?? true,
          audio_retention_mode: c.audio_retention_mode ?? null,
          audio_retention_days: c.audio_retention_days ?? null,
          transcript_retention_mode: c.transcript_retention_mode ?? null,
          transcript_retention_months: c.transcript_retention_months ?? null,
        });
      })
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, [id]);

  // Suggested wiki updates: entries and relationships both count (#375). A
  // failed read is reported rather than swallowed — "we could not ask" and
  // "there is nothing pending" are different answers for a GM.
  useEffect(() => {
    if (!isGm) return;
    const controller = new AbortController();
    const { signal } = controller;
    setProposalsError(null);
    Promise.all([
      fetchLoreProposals(id, { signal }),
      fetchRelationshipProposals(id, { signal }),
    ])
      .then(([entryProposals, relationshipProposals]) => {
        setLoreProposals(entryProposals ?? []);
        setRelProposals(relationshipProposals ?? []);
      })
      .catch((e) => {
        if (e.name !== "AbortError") setProposalsError(PROPOSALS_ERROR);
      });
    return () => controller.abort();
  }, [id, isGm]);

  const pendingSuggestions = loreProposals.length + relProposals.length;

  // Only a GM sees the settings form, so only a GM needs the language list.
  // Failing quietly is right here: the select still offers "Detect
  // automatically", which is the default and the safe answer.
  useEffect(() => {
    if (!isGm) return;
    fetchTranscriptionLanguages()
      .then((data) => setTranscriptionLanguages(data?.languages ?? []))
      .catch(() => {});
  }, [isGm]);

  // May this campaign bring its own AI providers? (#128) An instance switch,
  // read from the capabilities endpoint rather than inferred from a 403 on the
  // ai-settings route — that 403 is equally the answer for "you are not the
  // GM", and a panel that appears or not should not depend on telling two
  // different refusals apart. Defaults to hidden if the read fails.
  useEffect(() => {
    if (!isGm) return undefined;
    const controller = new AbortController();
    fetchInstanceSettings({ signal: controller.signal })
      .then((data) => setAiOverridesAllowed(Boolean(data?.allow_campaign_ai_overrides)))
      .catch(() => setAiOverridesAllowed(false));
    return () => controller.abort();
  }, [isGm]);

  useEffect(() => {
    if (!isGm) {
      setUnlinkedMembers([]);
      setIncludeTranscriptSearch(false);
      return;
    }
    const controller = new AbortController();
    fetchUnlinkedMembers(id, { signal: controller.signal })
      .then(setUnlinkedMembers)
      .catch(() => {});
    return () => controller.abort();
  }, [id, isGm]);

  useEffect(() => {
    if (!canManageMembership) {
      setJoinRequests([]);
      return;
    }
    const controller = new AbortController();
    listJoinRequests(id, { signal: controller.signal })
      .then((rows) => setJoinRequests(rows ?? []))
      .catch(() => {});
    return () => controller.abort();
  }, [id, canManageMembership]);

  // A pending ownership offer (#644). The backend answers null for anyone who
  // is neither the owner nor the recipient, so every member can ask. Re-read
  // when the owner changes, since the old answer was about the old owner.
  useEffect(() => {
    if (!ownerId) return undefined;
    const controller = new AbortController();
    fetchOwnershipOffer(id, { signal: controller.signal })
      .then((offer) => setOwnershipOffer(offer ?? null))
      .catch(() => setOwnershipOffer(null));
    return () => controller.abort();
  }, [id, ownerId]);

  // Game system registry (#135) — only GMs can link/edit it or see the nudge.
  useEffect(() => {
    if (!isGm) return;
    const controller = new AbortController();
    fetchGameSystems({ signal: controller.signal })
      .then((data) => setGameSystems(data ?? []))
      .catch((e) => {
        if (e.name !== "AbortError") setGameSystems([]);
      })
      .finally(() => setGameSystemsLoading(false));
    return () => controller.abort();
  }, [isGm]);

  // Stat-conversion queue (#145) — GM-only, and only meaningful once the
  // campaign links a registry system (the wizard's "step 1"). The endpoint
  // returns [] when unlinked/schema-less, but we also gate the section render
  // on game_system_ref so players and unlinked campaigns never fetch it.
  // Guard on the id the effect actually depends on, so the dependency list is
  // the whole of what the effect reads. It used to read the ref object and
  // depend on its id, which is a difference exhaustive-deps could see and
  // nobody else could (#182).
  const linkedSystemId = campaign?.game_system_ref?.id ?? null;
  useEffect(() => {
    if (!isGm || !linkedSystemId) {
      setConvertQueue(null);
      return undefined;
    }
    const controller = new AbortController();
    setConvertQueueLoading(true);
    setConvertQueueError(null);
    fetchConvertStatsQueue(id, { signal: controller.signal })
      .then((items) => setConvertQueue(items ?? []))
      .catch((e) => {
        if (e.name !== "AbortError") {
          setConvertQueue([]);
          setConvertQueueError(e.message);
        }
      })
      .finally(() => setConvertQueueLoading(false));
    return () => controller.abort();
  }, [id, isGm, linkedSystemId]);

  // Availability conflict hints for the new-session proposed times (#104,
  // lighter-weight sibling of the VotingGrid overlay).
  useEffect(() => {
    if (!showNewSession || makeRecurring) {
      setSessionTimeConflicts({});
      return;
    }
    const isoTimes = sessionForm.times
      .slice(0, sessionTimeCount)
      .map((t) => (t ? zonedNaiveToUtcIso(t, campaign?.timezone) : null));
    if (isoTimes.every((t) => !t)) {
      setSessionTimeConflicts({});
      return;
    }
    const controller = new AbortController();
    // Only request the filled-in slots, but keep track of their original index.
    const filledIndexes = isoTimes
      .map((t, idx) => (t ? idx : null))
      .filter((idx) => idx !== null);
    const filledTimes = filledIndexes.map((idx) => isoTimes[idx]);
    fetchCampaignAvailability(id, filledTimes, { signal: controller.signal })
      .then((res) => {
        const byIndex = {};
        filledIndexes.forEach((idx, i) => {
          const conflicted = (res.members ?? [])
            .filter((m) => m.verdicts?.[i] === "absent" || m.verdicts?.[i] === "unavailable")
            .map((m) => m.display_name);
          if (conflicted.length > 0) byIndex[idx] = conflicted;
        });
        setSessionTimeConflicts(byIndex);
      })
      .catch((e) => {
        if (e.name !== "AbortError") setSessionTimeConflicts({});
      });
    return () => controller.abort();
  }, [id, showNewSession, makeRecurring, sessionTimeCount, sessionForm.times, campaign?.timezone]);

  // ── Campaign handlers ──────────────────────────────────────────────────────
  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setEditError(null);
    try {
      const minutesList = remindersToMinutes(editForm.reminders);
      const autoCloseHours = parseInt(editForm.vote_auto_close_hours, 10);
      const quorumMinPlayers = parseInt(editForm.quorum_min_players, 10);
      const highlightsMaxQuotes = parseInt(editForm.highlights_max_quotes, 10);
      const updated = await updateCampaign(id, {
        name: editForm.name,
        game_system: editForm.game_system || null,
        game_system_id: editForm.game_system_id || null,
        description: editForm.description || null,
        discord_webhook_url: editForm.discord_webhook_url || null,
        guild_id: editForm.guild_id || null,
        notification_channel_id: editForm.notification_channel_id || null,
        timezone: editForm.timezone || null,
        reminder_offsets_minutes: minutesList.length > 0 ? minutesList : null,
        vote_notification_mode: editForm.vote_notification_mode || null,
        vote_auto_close_hours: autoCloseHours > 0 ? autoCloseHours : null,
        quorum_min_players: quorumMinPlayers > 0 ? quorumMinPlayers : null,
        recap_email_enabled: editForm.recap_email_enabled,
        journal_entry_enabled: editForm.journal_entry_enabled,
        narrative_style: editForm.narrative_style || null,
        transcription_language: editForm.transcription_language || null,
        players_can_add_loot: editForm.players_can_add_loot,
        // Column is NOT NULL (default 5) — never send null; fall back to the
        // default if the input was cleared to empty.
        highlights_max_quotes: Math.min(20, Math.max(0, Number.isFinite(highlightsMaxQuotes) ? highlightsMaxQuotes : 5)),
        highlights_in_discord: editForm.highlights_in_discord,
        attendance_autofill: editForm.attendance_autofill,
        recap_in_reminder: editForm.recap_in_reminder,
        audio_retention_mode: editForm.audio_retention_mode || null,
        audio_retention_days: editForm.audio_retention_mode === "retain_days"
          ? (parseInt(editForm.audio_retention_days, 10) || null)
          : null,
        transcript_retention_mode: editForm.transcript_retention_mode || null,
        transcript_retention_months: editForm.transcript_retention_mode === "retain_months"
          ? (parseInt(editForm.transcript_retention_months, 10) || null)
          : null,
      });
      setCampaign(updated);
      setEditing(false);
    } catch (e) {
      setEditError(e.message);
    } finally {
      setSaving(false);
    }
  };

  // A snowflake is 17–20 digits. Anything else cannot resolve, and stored as-is
  // it is indistinguishable from a working ID until notifications quietly stop.
  const channelIdLooksWrong = (() => {
    const value = (editForm.notification_channel_id ?? "").trim();
    return value !== "" && !/^\d{17,20}$/.test(value);
  })();

  // Test one route to Discord at a time (#369). The old single button published
  // a Redis event and called that success, which is the exact failure this
  // issue is about: publishing always works, delivering is what breaks. The
  // backend now waits for the bot to actually post before answering, and a
  // channel result also updates the campaign's delivery status — so a passing
  // test clears the warning banner and a failing one raises it immediately.
  const handleCampaignDiscordTest = async (target) => {
    setTestNotifying(target);
    setTestNotifyStatus((prev) => ({ ...prev, [target]: null }));
    try {
      const result = await testCampaignDiscord(id, {
        target,
        guild_id: (editForm.guild_id ?? "").trim() || null,
        channel_id: (editForm.notification_channel_id ?? "").trim() || null,
        webhook_url: (editForm.discord_webhook_url ?? "").trim() || null,
      });
      setTestNotifyStatus((prev) => ({ ...prev, [target]: result }));
      if (target === "channel") {
        // The test just rewrote discord_delivery_status server-side; re-read it
        // so the banner above agrees with the answer next to the button.
        const refreshed = await fetchCampaign(id).catch(() => null);
        if (refreshed) setCampaign(refreshed);
      }
    } catch (e) {
      setTestNotifyStatus((prev) => ({ ...prev, [target]: { ok: false, error: e.message } }));
    } finally {
      setTestNotifying(null);
    }
  };

  // "Check the channel ID in Edit campaign" has to actually take you there —
  // the field lives inside a collapsed form, which is how a wrong ID stayed
  // wrong (#369).
  const handleGoToChannelField = () => {
    setEditing(true);
    // After the edit form has rendered; the field does not exist before then.
    window.setTimeout(() => {
      channelIdInputRef.current?.scrollIntoView({ block: "center" });
      channelIdInputRef.current?.focus();
    }, 0);
  };

  // Each first-run checklist item has to land on the control that completes it,
  // not near it (#387). Three of the four live behind a disclosure, so opening
  // the disclosure is part of the navigation; the focus/scroll runs on the next
  // tick because the target does not exist until that render.
  const revealAfterRender = (ref) => {
    window.setTimeout(() => {
      // Optional calls, not just optional chaining on the ref: jsdom has no
      // scrollIntoView at all, so an unguarded call throws out of a timer with
      // nobody to catch it.
      ref.current?.scrollIntoView?.({ block: "center" });
      ref.current?.focus?.();
    }, 0);
  };

  const handleFirstRunAction = (itemId) => {
    if (itemId === "timezone") {
      setEditing(true);
      revealAfterRender(timezoneSelectRef);
    } else if (itemId === "invite") {
      setShowInvite(true);
      revealAfterRender(inviteSectionRef);
    } else if (itemId === "discord") {
      handleGoToChannelField();
    } else if (itemId === "session") {
      setSessionTab("upcoming");
      setShowNewSession(true);
      revealAfterRender(newSessionRef);
    }
  };

  // Suggested registry match for the campaign's free-text game system (#135).
  // Only offered while unlinked, non-blank, and not already dismissed.
  const gameSystemNudgeMatch =
    isGm && campaign && !campaign.game_system_ref && campaign.game_system
      ? findGameSystemMatch(gameSystems, campaign.game_system)
      : null;
  const showGameSystemNudge = !!gameSystemNudgeMatch && !nudgeDismissed;

  const handleAcceptGameSystemNudge = async () => {
    if (!gameSystemNudgeMatch) return;
    setNudgeSaving(true);
    setNudgeError(null);
    try {
      // Only the link id is sent — the free-text `game_system` column is
      // left untouched (PATCH is a partial update; see campaign_service).
      const updated = await updateCampaign(id, { game_system_id: gameSystemNudgeMatch.id });
      setCampaign(updated);
      setEditForm((f) => ({ ...f, game_system_id: gameSystemNudgeMatch.id }));
    } catch (e) {
      setNudgeError(e.message);
    } finally {
      setNudgeSaving(false);
    }
  };

  const handleDismissGameSystemNudge = () => {
    try {
      localStorage.setItem(`qb:gameSystemNudgeDismissed:${id}`, "1");
    } catch {
      // localStorage may be unavailable (private browsing, quota) — the
      // nudge just reappears on reload in that case, not worth surfacing.
    }
    setNudgeDismissed(true);
  };

  // Start a convert_stats draft for an eligible entry and jump to the draft
  // review page, where the GM approves/discards the proposed stat block (#145).
  const handleConvertEntry = async (entryId) => {
    setConvertStartingId(entryId);
    setConvertQueueError(null);
    try {
      await startLoreDraft(id, entryId, { mode: "convert_stats" });
      navigate(`/campaigns/${id}/wiki/${entryId}/draft`);
    } catch (e) {
      setConvertQueueError(e.message);
      setConvertStartingId(null);
    }
  };

  // ── Characters (#330) — one shared add/edit form for self and GM-on-behalf ─
  //
  // A member's characters are the source of truth for who they're playing;
  // `lore_entry_id` may only be set when a GM is acting on someone *else's*
  // character (mirrors the backend's `_authorise_character_action` rule), so
  // the wiki-link selector only renders in that case.

  const startAddCharacter = (targetUserId) => {
    setActionError(null);
    setCharacterFormError(null);
    setCharacterForm({ name: "", pronouns: "", sheet_url: "", sheet_notes: "", heard_as: "", lore_entry_id: "" });
    setCharacterFormFor({ userId: targetUserId, characterId: null });
  };

  const startEditCharacter = (targetUserId, character) => {
    const exactMatch = !character.lore_entry_id
      ? playerCharacterEntries.find(
          (entry) => normaliseCharacterTitle(entry.title) === normaliseCharacterTitle(character.name)
        )
      : null;
    setActionError(null);
    setCharacterFormError(null);
    setCharacterForm({
      name: character.name ?? "",
      pronouns: character.pronouns ?? "",
      sheet_url: character.sheet_url ?? "",
      sheet_notes: character.sheet_notes ?? "",
      heard_as: (character.heard_as ?? []).join(", "),
      lore_entry_id: character.lore_entry_id ?? exactMatch?.id ?? "",
    });
    setCharacterFormFor({ userId: targetUserId, characterId: character.id });
  };

  const cancelCharacterForm = () => {
    setCharacterFormFor(null);
    setCharacterFormError(null);
  };

  const handleCharacterFormLoreChange = (entryId) => {
    setCharacterForm((prev) => ({ ...prev, lore_entry_id: entryId }));
    if (!entryId) return;
    const entry = playerCharacterEntries.find((candidate) => candidate.id === entryId);
    if (!entry) return;
    setCharacterForm((prev) => ({
      ...prev,
      name: entry.title ?? prev.name,
      pronouns: entry.pronouns ?? prev.pronouns,
    }));
  };

  const handleSaveCharacter = async (e) => {
    e.preventDefault();
    if (!characterFormFor) return;
    const { userId: targetUserId, characterId } = characterFormFor;
    const gmActingForOther = isGm && targetUserId !== user?.id;
    setSavingCharacter(true);
    setCharacterFormError(null);
    try {
      const payload = {
        name: characterForm.name.trim(),
        pronouns: characterForm.pronouns.trim() || null,
        // Always sent, and always a list (#579). An empty box is `[]`, which is
        // how the list is cleared — the backend reads a null as "not changing
        // this", so omitting it could never remove the last alias.
        heard_as: characterForm.heard_as
          .split(",")
          .map((alias) => alias.trim())
          .filter(Boolean),
      };
      // A player's sheet URL and notes are theirs. The backend discards these
      // from a GM acting on someone else, so sending them anyway would quietly
      // throw away whatever the GM typed.
      if (!gmActingForOther) {
        payload.sheet_url = characterForm.sheet_url.trim() || null;
        payload.sheet_notes = characterForm.sheet_notes.trim() || null;
      }
      let saved;
      if (characterId) {
        if (gmActingForOther) payload.lore_entry_id = characterForm.lore_entry_id || null;
        saved = await updateCharacter(id, targetUserId, characterId, payload);
        setMembers((prev) =>
          prev.map((m) =>
            m.user_id === targetUserId
              ? { ...m, characters: (m.characters ?? []).map((c) => (c.id === saved.id ? saved : c)) }
              : m
          )
        );
      } else {
        saved = await createCharacter(id, targetUserId, payload);
        setMembers((prev) =>
          prev.map((m) => {
            if (m.user_id !== targetUserId) return m;
            const existing = m.characters ?? [];
            return {
              ...m,
              characters: saved.is_active
                ? [...existing.map((c) => ({ ...c, is_active: false })), saved]
                : [...existing, saved],
            };
          })
        );
      }
      const refreshedLore = await fetchLoreEntries(id);
      setLoreEntries(refreshedLore ?? []);
      setCharacterFormFor(null);
    } catch (e) {
      setCharacterFormError(e.message);
    } finally {
      setSavingCharacter(false);
    }
  };

  const handleActivateCharacter = async (targetUserId, character) => {
    setActionError(null);
    setActivatingCharacterId(character.id);
    try {
      const activated = await activateCharacter(id, targetUserId, character.id);
      setMembers((prev) =>
        prev.map((m) =>
          m.user_id === targetUserId
            ? {
                ...m,
                characters: (m.characters ?? []).map((c) => ({ ...c, is_active: c.id === activated.id })),
              }
            : m
        )
      );
    } catch (e) {
      setActionError(e.message);
    } finally {
      setActivatingCharacterId(null);
    }
  };

  const handleDeleteCharacter = async (targetUserId, character) => {
    if (!confirm(`Delete ${character.name}? This also drops its wiki link.`)) return;
    setActionError(null);
    setDeletingCharacterId(character.id);
    try {
      await deleteCharacter(id, targetUserId, character.id);
      setMembers((prev) =>
        prev.map((m) => {
          if (m.user_id !== targetUserId) return m;
          const remaining = (m.characters ?? []).filter((c) => c.id !== character.id);
          if (character.is_active && remaining.length > 0) {
            // Mirrors the backend's promotion rule (delete_character): the
            // remaining character with the lowest `position` becomes active.
            const promoted = remaining.reduce((min, c) => (c.position < min.position ? c : min));
            return { ...m, characters: remaining.map((c) => ({ ...c, is_active: c.id === promoted.id })) };
          }
          return { ...m, characters: remaining };
        })
      );
      // Close the edit form if it was open for the character we just deleted.
      setCharacterFormFor((prev) =>
        prev && prev.userId === targetUserId && prev.characterId === character.id ? null : prev
      );
    } catch (e) {
      setActionError(e.message);
    } finally {
      setDeletingCharacterId(null);
    }
  };

  const openDeleteModal = () => {
    setDeleteConfirmText("");
    setDeleteError(null);
    setDeleteModalOpen(true);
  };

  const handleDelete = async () => {
    setDeleteBusy(true);
    setDeleteError(null);
    try {
      await deleteCampaign(id, campaign.name);
      navigate("/dashboard");
    } catch (e) {
      setDeleteError(e.message);
    } finally {
      setDeleteBusy(false);
    }
  };

  const handleExport = async () => {
    setExportingCampaign(true);
    try {
      await exportCampaign(id, campaign.name);
    } catch (e) {
      setActionError(e.message);
    } finally {
      setExportingCampaign(false);
    }
  };

  const handleArchiveCampaign = async () => {
    if (!confirm(`Archive "${campaign.name}"? It will move out of the default active dashboard list.`)) return;
    setArchiveBusy(true);
    try {
      const updated = await archiveCampaign(id);
      setCampaign(updated);
    } catch (e) {
      setActionError(e.message);
    } finally {
      setArchiveBusy(false);
    }
  };

  const handleRestoreCampaign = async () => {
    setArchiveBusy(true);
    try {
      const updated = await restoreCampaign(id);
      setCampaign(updated);
    } catch (e) {
      setActionError(e.message);
    } finally {
      setArchiveBusy(false);
    }
  };

  const handleJoinRequest = async (joinRequest, approve) => {
    setJoinRequestBusy(joinRequest.id);
    try {
      if (approve) {
        await approveJoinRequest(id, joinRequest.id);
        // Re-fetch rather than inventing the member row: it carries role and
        // character fields this request does not.
        setMembers(await fetchMembers(id));
      } else {
        await declineJoinRequest(id, joinRequest.id);
      }
      setJoinRequests((prev) => prev.filter((r) => r.id !== joinRequest.id));
    } catch (e) {
      setActionError(e.message);
    } finally {
      setJoinRequestBusy(null);
    }
  };

  // Owner only (#644). The member list is updated in place, which is also what
  // moves the no-GM banner: `hasGm` is read from it.
  const handleRoleChange = async (member, role) => {
    const verb = role === "gm" ? "Make" : "Remove";
    const what = role === "gm"
      ? `${member.display_name} a GM`
      : `the GM role from ${member.display_name}`;
    if (!confirm(`${verb} ${what}?`)) return;
    setRoleBusyFor(member.user_id);
    try {
      const updated = await setMemberRole(id, member.user_id, role);
      setMembers((prev) =>
        prev.map((m) => (m.user_id === member.user_id ? { ...m, ...(updated ?? { role }) } : m)),
      );
    } catch (e) {
      setActionError(e.message);
    } finally {
      setRoleBusyFor(null);
    }
  };

  // Who may remove whom (#644): nobody removes the owner or themselves; the
  // owner removes anyone else; a GM removes players only, because removing a
  // GM also takes their role and roles are the owner's call.
  const canRemoveMember = (m) => {
    if (m.user_id === user?.id || m.user_id === ownerId) return false;
    if (isOwner) return true;
    return isGm && m.role !== "gm";
  };

  const handleRemoveMember = async (memberId, displayName) => {
    if (!confirm(`Remove ${displayName} from this campaign?`)) return;
    try {
      await removeMember(id, memberId);
      setMembers((prev) => prev.filter((m) => m.user_id !== memberId));
    } catch (e) {
      setActionError(e.message);
    }
  };

  const startEraseMember = (member) => {
    setEraseTarget(member);
    setEraseConfirmText("");
    setEraseRegenerate(false);
    setEraseError(null);
    setEraseSuccess(null);
  };

  const cancelEraseMember = () => {
    setEraseTarget(null);
    setEraseConfirmText("");
    setEraseRegenerate(false);
    setEraseError(null);
  };

  const handleEraseMember = async () => {
    if (!eraseTarget) return;
    setEraseSaving(true);
    setEraseError(null);
    try {
      await eraseMemberRecordings(id, eraseTarget.user_id, { regenerate_summaries: eraseRegenerate });
      setEraseTarget(null);
      setEraseConfirmText("");
      setEraseRegenerate(false);
      setEraseSuccess("Erasure queued — it runs in the background and may take a few minutes.");
    } catch (e) {
      setEraseError(e.message);
    } finally {
      setEraseSaving(false);
    }
  };

  const handleAddMemberSearch = async (q) => {
    setAddMemberQuery(q);
    if (!q.trim()) { setAddMemberResults([]); return; }
    setAddMemberLoading(true);
    try {
      const results = await searchNonMembers(id, q);
      setAddMemberResults(results);
    } catch {
      setAddMemberResults([]);
    } finally {
      setAddMemberLoading(false);
    }
  };

  const handleAddMember = async (userId) => {
    try {
      const newMember = await addMember(id, userId);
      setMembers((prev) => [...prev, newMember]);
      setShowAddMember(false);
      setAddMemberQuery("");
      setAddMemberResults([]);
    } catch (e) {
      setActionError(e.message);
    }
  };

  const handleStubAssignSearch = async (q) => {
    setStubAssignQuery(q);
    if (!q.trim()) { setStubAssignResults([]); return; }
    setStubAssignLoading(true);
    try {
      const results = await searchNonMembers(id, q);
      setStubAssignResults(results);
    } catch {
      setStubAssignResults([]);
    } finally {
      setStubAssignLoading(false);
    }
  };

  const startAssignStub = (stubId) => {
    setAssigningStubId(stubId);
    setStubAssignQuery("");
    setStubAssignResults([]);
    setActionError(null);
  };

  const cancelAssignStub = () => {
    setAssigningStubId(null);
    setStubAssignQuery("");
    setStubAssignResults([]);
  };

  const handleAssignStub = async (stubId, userId) => {
    setStubAssignSaving(true);
    try {
      const newMember = await assignUnlinkedMember(id, stubId, userId);
      setMembers((prev) => [...prev, newMember]);
      setUnlinkedMembers((prev) => prev.filter((stub) => stub.id !== stubId));
      setAssigningStubId(null);
      setStubAssignQuery("");
      setStubAssignResults([]);
    } catch (e) {
      setActionError(e.message);
    } finally {
      setStubAssignSaving(false);
    }
  };

  const handleLeaveCampaign = async () => {
    if (!confirm(`Leave "${campaign.name}"? You will need a new invite code to rejoin.`)) return;
    try {
      await leaveCampaign(id);
      navigate("/dashboard");
    } catch (e) {
      setActionError(e.message);
    }
  };

  // ── Milestone handlers ─────────────────────────────────────────────────────
  const handleCreateMilestone = async (e) => {
    e.preventDefault();
    if (!milestoneForm.title.trim()) return;
    setSavingMilestone(true);
    setMilestoneError(null);
    try {
      const created = await createMilestone(id, {
        title: milestoneForm.title.trim(),
        description: milestoneForm.description.trim() || null,
        session_id: milestoneForm.session_id || null,
        // Milestone dates are floating calendar dates (#95): anchor at UTC noon
        // so the day never shifts across viewer timezones.
        milestone_date: floatingDateToUtcIso(milestoneForm.milestone_date),
        icon: milestoneForm.icon || null,
      });
      setMilestones((prev) => [...prev, created]);
      setMilestoneForm({ title: "", description: "", session_id: "", milestone_date: "", icon: "" });
      setShowNewMilestone(false);
    } catch (e) {
      setMilestoneError(e.message);
    } finally {
      setSavingMilestone(false);
    }
  };

  const handleUpdateMilestone = async (e, milestoneId) => {
    e.preventDefault();
    setSavingMilestone(true);
    setMilestoneError(null);
    try {
      const updated = await updateMilestone(id, milestoneId, {
        title: editMilestoneForm.title || undefined,
        description: editMilestoneForm.description || null,
        session_id: editMilestoneForm.session_id || null,
        // Floating calendar date (#95) — see handleCreateMilestone.
        milestone_date: floatingDateToUtcIso(editMilestoneForm.milestone_date),
        icon: editMilestoneForm.icon || null,
      });
      setMilestones((prev) => prev.map((m) => m.id === milestoneId ? updated : m));
      setEditingMilestone(null);
    } catch (e) {
      setMilestoneError(e.message);
    } finally {
      setSavingMilestone(false);
    }
  };

  const handleDeleteMilestone = async (milestoneId) => {
    if (!confirm("Delete this milestone?")) return;
    try {
      await deleteMilestone(id, milestoneId);
      setMilestones((prev) => prev.filter((m) => m.id !== milestoneId));
    } catch (e) {
      setActionError(e.message);
    }
  };

  // ── Session handlers ───────────────────────────────────────────────────────

  const handleCreateSession = async (e) => {
    e.preventDefault();
    setCreatingSession(true);
    setSessionError(null);
    try {
      const times = sessionForm.times
        .slice(0, sessionTimeCount)
        .filter(Boolean)
        // Picker values are campaign-zone wall-clock times (#95).
        .map((t) => zonedNaiveToUtcIso(t, campaign?.timezone));
      if (times.length < sessionTimeCount) throw new Error("Please fill in all proposed times");
      const created = await createSession(id, {
        title: sessionForm.title || null,
        description: sessionForm.description || null,
        scheduling_mode: sessionForm.scheduling_mode,
        proposed_times: times,
      });
      setSessions((prev) => [created, ...prev]);
      setShowNewSession(false);
      setSessionForm({ title: "", description: "", scheduling_mode: "vote", times: ["", ""] });
    } catch (e) {
      setSessionError(e.message);
    } finally {
      setCreatingSession(false);
    }
  };

  const resetSessionForm = () => {
    setSessionForm({ title: "", description: "", scheduling_mode: "vote", times: ["", ""] });
    setMakeRecurring(false);
    setSeriesForm({
      cadence: "weekly", weekday: 0, time_of_day: "", start_date: "",
      endMode: "open", until_date: "", count: 1, default_duration_minutes: 180,
    });
  };

  const handleCreateSeries = async (e) => {
    e.preventDefault();
    setCreatingSession(true);
    setSessionError(null);
    setSeriesSuccess(null);
    try {
      if (!seriesForm.time_of_day) throw new Error("Please choose a time of day");
      if (!seriesForm.start_date) throw new Error("Please choose a start date");
      await createSeries(id, {
        cadence: seriesForm.cadence,
        weekday: Number(seriesForm.weekday),
        // Raw campaign-zone wall-clock value from <input type="time"> — the
        // backend stores/interprets it in the campaign's zone, no conversion.
        time_of_day: seriesForm.time_of_day,
        start_date: seriesForm.start_date,
        until_date: seriesForm.endMode === "until" ? (seriesForm.until_date || null) : null,
        count: seriesForm.endMode === "count" ? (parseInt(seriesForm.count, 10) || null) : null,
        default_duration_minutes: parseInt(seriesForm.default_duration_minutes, 10),
        title_template: sessionForm.title.trim() || null,
      });
      setSeriesSuccess("Recurring series created — sessions will appear automatically.");
      setShowNewSession(false);
      resetSessionForm();
    } catch (e) {
      setSessionError(e.message);
    } finally {
      setCreatingSession(false);
    }
  };

  const setTime = (idx, val) =>
    setSessionForm((f) => { const times = [...f.times]; times[idx] = val; return { ...f, times }; });
  const addTimeSlot = () =>
    setSessionForm((f) => ({ ...f, times: [...f.times, ""] }));
  const removeTimeSlot = (idx) =>
    setSessionForm((f) => ({ ...f, times: f.times.filter((_, i) => i !== idx) }));

  const reuseAsNewSession = (s) => {
    setSessionForm({
      title: s.title ?? "",
      description: s.description ?? "",
      scheduling_mode: "vote",
      times: ["", ""],
    });
    setShowNewSession(true);
    setSessionTab("upcoming");
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const handleEndSession = async (sessionId) => {
    if (!confirm("Mark this session as completed?")) return;
    try {
      const updated = await completeSession(sessionId);
      setSessions((prev) => prev.map((s) => s.id === updated.id ? updated : s));
    } catch (e) {
      setActionError(e.message);
    }
  };

  // Reversible transitions (#416) — undo a completed/cancelled session the
  // GM closed out too early. Same list-refresh pattern as handleEndSession.
  const handleUncompleteSession = async (sessionId) => {
    if (!confirm("Undo completion and reopen this session?")) return;
    try {
      const updated = await uncompleteSession(sessionId);
      setSessions((prev) => prev.map((s) => s.id === updated.id ? updated : s));
    } catch (e) {
      setActionError(e.message);
    }
  };

  const handleUncancelSession = async (sessionId) => {
    if (!confirm("Reinstate this cancelled session?")) return;
    try {
      const updated = await uncancelSession(sessionId);
      setSessions((prev) => prev.map((s) => s.id === updated.id ? updated : s));
    } catch (e) {
      setActionError(e.message);
    }
  };

  const handleSessionSearch = async (e) => {
    e.preventDefault();
    const query = sessionSearchQuery.trim();
    if (query.length < 2) {
      setSessionSearchResults([]);
      setSessionSearchHasRun(false);
      return;
    }
    setSessionSearchLoading(true);
    setSessionSearchError(null);
    try {
      const results = await searchSessionMemory(id, query, {
        includeTranscripts: isGm && includeTranscriptSearch,
      });
      setSessionSearchResults(results);
      setSessionSearchHasRun(true);
    } catch (err) {
      setSessionSearchError(err.message);
    } finally {
      setSessionSearchLoading(false);
    }
  };

  const handleOpenMergeNotes = async (cancelledSession) => {
    setMergeSource(cancelledSession);
    setMergeTargetId("");
    setMergeContent("");
    setMergeError(null);
    setMergeLoading(true);
    try {
      const notes = await fetchMyNotes(cancelledSession.id);
      const pub = notes.find((n) => n.visibility === "public");
      setMergeContent(pub?.content ?? "");
    } catch {
      setMergeContent("");
    } finally {
      setMergeLoading(false);
    }
  };

  const handleMergeNotes = async (e) => {
    e.preventDefault();
    if (!mergeTargetId || !mergeContent.trim()) return;
    setMergeSaving(true);
    setMergeError(null);
    try {
      await upsertMyNote(mergeTargetId, mergeContent.trim(), "public");
      setMergeSource(null);
    } catch (err) {
      setMergeError(err.message);
    } finally {
      setMergeSaving(false);
    }
  };

  // ── Loading / error states ─────────────────────────────────────────────────
  if (loading) {
    return (
      <div className="flex h-screen items-center justify-center bg-white dark:bg-gray-950">
        <p className="text-gray-500">Loading…</p>
      </div>
    );
  }

  if (error || !campaign) {
    return (
      <div className="flex h-screen flex-col items-center justify-center bg-white dark:bg-gray-950 gap-4">
        <p className="text-red-400">{error ?? "Campaign not found."}</p>
        <Link to="/dashboard" className="text-sm text-indigo-400 hover:underline">Back to dashboard</Link>
      </div>
    );
  }

  async function loadMoreSessions() {
    setLoadingMoreSessions(true);
    try {
      const { items, total } = await fetchSessionsPage(id, { offset: sessions.length });
      setSessions((prev) => [...prev, ...items]);
      setSessionsTotal(total);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoadingMoreSessions(false);
    }
  }

  // ── Derived ────────────────────────────────────────────────────────────────
  const upcomingSessions  = sessions.filter((s) => s.status === "proposed" || s.status === "confirmed" || s.status === "in_progress");
  const completedSessions = sessions.filter((s) => s.status === "completed");
  const cancelledSessions = sessions.filter((s) => s.status === "cancelled");
  // Un-archiving is the owner's, and an instance admin keeps it for recovery (#644).
  const canRestoreArchivedCampaign = Boolean((isOwner || user?.is_admin) && campaign.is_archived);
  const playerCharacterEntries = loreEntries
    .filter((entry) => entry.entry_type === "player_character")
    .sort((a, b) => a.title.localeCompare(b.title));
  const playerCharacterEntryById = Object.fromEntries(playerCharacterEntries.map((entry) => [entry.id, entry]));

  // ── Render ─────────────────────────────────────────────────────────────────
  return (
    <div className="bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Link to="/dashboard" className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition text-sm">
            ← Campaigns
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <span className="font-semibold">{campaign.name}</span>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6">
        {actionError && (
          <p className="mb-4 rounded-lg bg-red-900/40 border border-red-800 px-4 py-2 text-sm text-red-300">
            {actionError}
          </p>
        )}

        {eraseSuccess && (
          <p className="mb-4 rounded-lg bg-green-900/40 border border-green-800 px-4 py-2 text-sm text-green-300">
            {eraseSuccess}
          </p>
        )}

        <OwnershipNotices
          campaign={campaign}
          currentUserId={user?.id}
          hasGm={hasGm}
          offer={ownershipOffer}
          onOfferChange={setOwnershipOffer}
          onCampaignChange={setCampaign}
          onError={setActionError}
        />

        {/* Discord notifications are going nowhere (#369).
            Deliberately here, at the top of the page, and not inside the
            collapsed Edit Campaign form: the whole failure mode is that a wrong
            channel ID is invisible, and a warning hidden behind the same
            disclosure as the field would inherit that. Shown to every member,
            not just the GM — a player wondering why the reminders stopped is
            owed the same answer, and the payload holds no secrets. */}
        {campaign.discord_delivery_status?.state === "failing" && (
          <section
            role="alert"
            className="mb-4 rounded-xl border border-red-900/50 bg-red-950/30 px-5 py-4"
          >
            <div className="flex items-start justify-between gap-4 flex-wrap">
              <div>
                <p className="text-sm font-semibold text-red-300">
                  Discord notifications are failing
                </p>
                <p className="mt-1 text-sm text-red-100/80">
                  {campaign.discord_delivery_status.message ||
                    "The bot could not post to this campaign's notification channel."}
                  {" "}Check the channel ID in Edit campaign.
                </p>
                {campaign.discord_delivery_status.at && (
                  <p className="mt-1 text-xs text-red-200/70">
                    Last attempt {new Date(campaign.discord_delivery_status.at).toLocaleString()}
                    {campaign.discord_delivery_status.channel_id
                      ? ` • channel ID ${campaign.discord_delivery_status.channel_id}`
                      : ""}
                  </p>
                )}
              </div>
              {isGm && (
                <button
                  onClick={handleGoToChannelField}
                  className="rounded-lg bg-red-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-red-500 transition"
                >
                  Fix the channel ID
                </button>
              )}
            </div>
          </section>
        )}

        {campaign.is_archived && (
          <section className="mb-4 rounded-xl border border-amber-900/50 bg-amber-950/30 px-5 py-4">
            <div className="flex items-center justify-between gap-4 flex-wrap">
              <div>
                <p className="text-sm font-semibold text-amber-300">Archived campaign</p>
                <p className="mt-1 text-sm text-amber-100/80">
                  This campaign is hidden from the default active dashboard list, but its history stays available here for reference and export. Scheduled sessions stay put and stop sending reminders.
                </p>
                {/* Name who can undo it, for everyone who cannot (#382). Since
                    #644 that is the campaign's owner, and an instance admin
                    for a campaign whose owner has gone. */}
                {!canRestoreArchivedCampaign && (
                  <p className="mt-1 text-sm text-amber-100/80">
                    Restoring it takes the campaign&apos;s owner
                    {campaign.owner?.display_name ? `, ${campaign.owner.display_name}` : ""}, or
                    an instance administrator.
                  </p>
                )}
                {campaign.archived_at && (
                  <p className="mt-1 text-xs text-amber-200/70">
                    Archived on {new Date(campaign.archived_at).toLocaleString()}
                  </p>
                )}
              </div>
              {canRestoreArchivedCampaign && (
                <button
                  onClick={handleRestoreCampaign}
                  disabled={archiveBusy}
                  className="rounded-lg bg-amber-600 px-3 py-1.5 text-sm font-medium hover:bg-amber-500 disabled:opacity-50 transition"
                >
                  {archiveBusy ? "Restoring..." : "Restore Campaign"}
                </button>
              )}
            </div>
          </section>
        )}

        {/* What a brand-new campaign still needs (#387). GM only — every item
            is a GM action — and never on an archived campaign, where "schedule
            your first session" is not advice. Renders nothing once the four
            are done, or once dismissed on this device. */}
        {isGm && !campaign.is_archived && (
          <FirstRunChecklist
            // Keyed by campaign: this page is not remounted when the route
            // param changes, and the dismissal is read once into state, so
            // without this the checklist would carry one campaign's "dismissed"
            // over to the next one you switch to.
            key={campaign.id}
            campaign={campaign}
            memberCount={members.length}
            sessionCount={sessionsTotal || sessions.length}
            onAction={handleFirstRunAction}
          />
        )}

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[320px_minmax(0,1fr)] xl:grid-cols-[320px_minmax(0,1fr)_300px] items-start">

          {/* ══ LEFT RAIL: Campaign info + members ══════════════════════════ */}
          <div className="min-w-0 space-y-5 lg:sticky lg:top-6">

            {/* ── Panel 1: Campaign info + invite + members ─────────────────── */}
            <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 overflow-hidden">
              {!editing ? (
                <div className="p-5">
                  <h2 className="text-lg font-bold leading-tight">{campaign.name}</h2>
                  {campaign.game_system && (
                    <p className="text-sm text-gray-600 dark:text-gray-400 mt-0.5 flex items-center gap-1.5">
                      {campaign.game_system}
                      {campaign.game_system_ref && (
                        <span className="rounded-full bg-indigo-900/30 px-1.5 py-0.5 text-[10px] font-medium text-indigo-300">
                          Linked
                        </span>
                      )}
                    </p>
                  )}
                  {showGameSystemNudge && (
                    <div className="mt-2 flex items-center justify-between gap-2 rounded-lg border border-indigo-900/50 bg-indigo-950/30 px-3 py-2 text-xs text-indigo-200">
                      <p>
                        This campaign's system looks like <strong>{gameSystemNudgeMatch.short_name}</strong> — link it? (You can undo this at any time.)
                      </p>
                      <div className="flex items-center gap-2 shrink-0">
                        <button
                          type="button"
                          onClick={handleAcceptGameSystemNudge}
                          disabled={nudgeSaving}
                          className="rounded border border-indigo-700 px-2 py-0.5 text-indigo-200 hover:border-indigo-500 transition disabled:opacity-50"
                        >
                          {nudgeSaving ? "Linking…" : "Link it"}
                        </button>
                        <button
                          type="button"
                          onClick={handleDismissGameSystemNudge}
                          className="text-indigo-300/70 hover:text-indigo-200 transition"
                        >
                          Dismiss
                        </button>
                      </div>
                    </div>
                  )}
                  {nudgeError && <p className="mt-1 text-xs text-red-400">{nudgeError}</p>}
                  {campaign.description && (
                    <p className="mt-2 text-sm text-gray-700 dark:text-gray-300">{campaign.description}</p>
                  )}
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <Link
                      to={`/campaigns/${id}/analytics`}
                      className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                    >
                      Analytics
                    </Link>
                    {isGm && (
                      <>
                        <button
                          onClick={() => setEditing(true)}
                          className="rounded-lg border border-gray-300 dark:border-gray-700 px-2.5 py-1 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition"
                        >
                          Edit
                        </button>
                        <button
                          onClick={handleExport}
                          disabled={exportingCampaign}
                          className="rounded-lg border border-gray-300 dark:border-gray-700 px-2.5 py-1 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition disabled:opacity-50"
                        >
                          {exportingCampaign ? "Exporting…" : "Export"}
                        </button>
                      </>
                    )}
                    {/* The campaign's lifecycle is the owner's, not every GM's
                        (#644) — and the owner may be a player. */}
                    {isOwner && (
                      <>
                        {!campaign.is_archived && (
                          <button
                            onClick={handleArchiveCampaign}
                            disabled={archiveBusy}
                            className="rounded-lg border border-amber-900 px-2.5 py-1 text-xs text-amber-300 hover:border-amber-700 transition disabled:opacity-50"
                          >
                            {archiveBusy ? "Archiving..." : "Archive"}
                          </button>
                        )}
                        <button
                          onClick={openDeleteModal}
                          className="rounded-lg border border-red-900 px-2.5 py-1 text-xs text-red-400 hover:border-red-700 transition"
                        >
                          Delete
                        </button>
                      </>
                    )}
                  </div>

                  {/* Members */}
                  <div className="mt-4 border-t border-gray-200 dark:border-gray-800 pt-3">
                    <div className="flex items-center justify-between mb-2">
                      <p className="text-xs font-medium text-gray-600 dark:text-gray-400 uppercase tracking-wide">
                        Members ({members.length})
                      </p>
                      <div className="flex items-center gap-2">
                        {/* Inviting is what you came to the member list to do
                            (#387). It used to be a "▼ Show invite code"
                            disclosure below the Archive/Delete row, nowhere
                            near the members, offering a bare code with no
                            instructions and no link. */}
                        {canManageMembership && (
                          <button
                            ref={inviteSectionRef}
                            onClick={() => setShowInvite((v) => !v)}
                            className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                          >
                            {showInvite ? "Hide invite" : "Invite players"}
                          </button>
                        )}
                        {canManageMembership && (
                          <button
                            // "+ Add" on its own is meaningless read aloud, and
                            // the milestone rail has a button by the same name.
                            aria-label="Add a member"
                            onClick={() => { setShowAddMember((v) => !v); setAddMemberQuery(""); setAddMemberResults([]); }}
                            className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                          >
                            + Add
                          </button>
                        )}
                        {/* Anyone but the owner can leave — the last GM too,
                            since #644. The owner transfers first. */}
                        {!isOwner && (
                          <button
                            onClick={handleLeaveCampaign}
                            className="text-xs text-red-500 hover:text-red-400 transition"
                          >
                            Leave
                          </button>
                        )}
                      </div>
                    </div>

                    {isOwner && (
                      <div className="mb-2">
                        <TransferOwnership
                          campaign={campaign}
                          members={members}
                          offer={ownershipOffer}
                          onOfferChange={setOwnershipOffer}
                          onError={setActionError}
                        />
                      </div>
                    )}

                    {canManageMembership && showInvite && (
                      <div className="mb-3 rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950/40 p-3">
                        <InvitePanel
                          campaignId={id}
                          joinRequiresApproval={campaign.join_requires_approval ?? false}
                          onApprovalChange={setCampaign}
                        />
                      </div>
                    )}

                    {/* Waiting for approval (#643). Not members: they are listed
                        apart, above the members, and nothing about the campaign
                        is visible to them until someone presses Approve. */}
                    {canManageMembership && joinRequests.length > 0 && (
                      <div className="mb-3 rounded-lg border border-amber-300 dark:border-amber-900/50 bg-amber-50 dark:bg-amber-950/30 p-2">
                        <p className="mb-1.5 text-xs font-medium text-amber-800 dark:text-amber-200">
                          Waiting for approval ({joinRequests.length})
                        </p>
                        <ul className="space-y-1">
                          {joinRequests.map((r) => (
                            <li key={r.id} data-testid="join-request" className="flex items-center gap-2 text-sm">
                              <span className="min-w-0 flex-1 truncate">
                                {r.display_name}
                                {r.invite_label && (
                                  <span className="ml-1.5 text-xs text-gray-500">via {r.invite_label}</span>
                                )}
                              </span>
                              <button
                                type="button"
                                onClick={() => handleJoinRequest(r, true)}
                                disabled={joinRequestBusy === r.id}
                                className="shrink-0 rounded bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-indigo-500 transition disabled:opacity-50"
                              >
                                Approve
                              </button>
                              <button
                                type="button"
                                onClick={() => handleJoinRequest(r, false)}
                                disabled={joinRequestBusy === r.id}
                                className="shrink-0 rounded border border-gray-300 dark:border-gray-700 px-2.5 py-1 text-xs text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500 transition disabled:opacity-50"
                              >
                                Decline
                              </button>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {/* Add member search (GM or owner) */}
                    {canManageMembership && showAddMember && (
                      <div className="mb-2">
                        <input
                          type="text"
                          autoFocus
                          placeholder="Search by name…"
                          value={addMemberQuery}
                          onChange={(e) => handleAddMemberSearch(e.target.value)}
                          className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-2 py-1 text-sm focus:outline-none focus:ring-1 focus:ring-indigo-500"
                        />
                        {addMemberLoading && (
                          <p className="mt-1 text-xs text-gray-500">Searching…</p>
                        )}
                        {addMemberResults.length > 0 && (
                          <ul className="mt-1 rounded border border-gray-200 dark:border-gray-700 divide-y divide-gray-100 dark:divide-gray-800">
                            {addMemberResults.map((u) => (
                              <li key={u.user_id}>
                                <button
                                  onClick={() => handleAddMember(u.user_id)}
                                  className="w-full flex items-center gap-2 px-2 py-1.5 text-sm hover:bg-indigo-50 dark:hover:bg-indigo-900/30 transition text-left"
                                >
                                  {u.avatar_url ? (
                                    <img src={u.avatar_url} alt="" className="h-5 w-5 rounded-full object-cover shrink-0" />
                                  ) : (
                                    <div className="h-5 w-5 rounded-full bg-gray-200 dark:bg-gray-700 flex items-center justify-center text-xs shrink-0">
                                      {u.display_name[0]?.toUpperCase()}
                                    </div>
                                  )}
                                  {u.display_name}
                                </button>
                              </li>
                            ))}
                          </ul>
                        )}
                        {/* "No users found." was a dead end (#387): this search
                            only ever matches people who already have an
                            account, which is exactly what a player being
                            invited for the first time does not have. */}
                        {!addMemberLoading && addMemberQuery.trim() && addMemberResults.length === 0 && (
                          <div className="mt-2 space-y-2">
                            <p className="text-xs text-gray-500">
                              No account found. Share the invite link instead — it works for
                              people who haven&apos;t signed up yet.
                            </p>
                            <InvitePanel campaignId={id} compact />
                          </div>
                        )}
                      </div>
                    )}

                    <ul className="space-y-1">
                      {members.map((m) => {
                        const characters = [...(m.characters ?? [])].sort((a, b) => a.position - b.position);
                        const hasMultipleCharacters = characters.length > 1;
                        const soleCharacter = characters.length === 1 ? characters[0] : null;
                        const canManageCharacters = isGm || m.user_id === user?.id;
                        const isEditingThisMember = characterFormFor?.userId === m.user_id;
                        return (
                          <li key={m.user_id} className="rounded-lg px-2 py-1.5 hover:bg-gray-200/50 dark:hover:bg-gray-800/50 transition">
                            {/* Row 1: role pill + name + (you) */}
                            <div className="flex items-center gap-2">
                              <span className={`rounded-full px-2 py-0.5 text-xs font-medium shrink-0 ${
                                m.role === "gm" ? "bg-amber-900/50 text-amber-300" : "bg-gray-200 dark:bg-gray-800 text-gray-600 dark:text-gray-400"
                              }`}>
                                {m.role === "gm" ? "GM" : "Player"}
                              </span>
                              {m.user_id === ownerId && (
                                <span
                                  data-testid="owner-badge"
                                  className="rounded-full border border-indigo-800 px-2 py-0.5 text-xs font-medium text-indigo-300 shrink-0"
                                >
                                  Owner
                                </span>
                              )}
                              <span className="text-sm">{m.display_name}</span>
                              {m.user_id === user?.id && (
                                <span className="text-xs text-gray-500 dark:text-gray-600">(you)</span>
                              )}
                            </div>

                            {/* Row 2: character(s). A single character renders exactly like the
                                pre-#330 one-character UI; 2+ render as a small marked list. */}
                            {soleCharacter && (
                              <div className="mt-0.5 pl-1 flex items-center gap-1.5 flex-wrap text-xs">
                                <span className="text-gray-500">as</span>
                                {soleCharacter.lore_entry_id && playerCharacterEntryById[soleCharacter.lore_entry_id] ? (
                                  <Link
                                    to={`/campaigns/${id}/wiki/${soleCharacter.lore_entry_id}`}
                                    className="hover:text-indigo-300 transition underline decoration-indigo-500/40"
                                  >
                                    {soleCharacter.name}
                                  </Link>
                                ) : (
                                  <span className="text-indigo-400">{soleCharacter.name}</span>
                                )}
                                {soleCharacter.pronouns && <span className="text-gray-500">({soleCharacter.pronouns})</span>}
                                {/* What the transcriber calls them, and gets corrected (#579). */}
                                {soleCharacter.heard_as?.length > 0 && (
                                  <span className="text-gray-500 dark:text-gray-600">
                                    also heard as {soleCharacter.heard_as.join(", ")}
                                  </span>
                                )}
                                {soleCharacter.sheet_url && (
                                  <a
                                    href={soleCharacter.sheet_url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="text-gray-500 hover:text-indigo-400 transition"
                                    onClick={(e) => e.stopPropagation()}
                                  >
                                    Sheet ↗
                                  </a>
                                )}
                              </div>
                            )}

                            {hasMultipleCharacters && (
                              <div className="mt-1 pl-1 space-y-1">
                                {characters.map((character) => {
                                  const linkedEntry = character.lore_entry_id ? playerCharacterEntryById[character.lore_entry_id] : null;
                                  return (
                                    <div
                                      key={character.id}
                                      className={`flex items-center gap-1.5 flex-wrap rounded px-1.5 py-1 text-xs ${
                                        character.is_active ? "bg-indigo-950/40" : "opacity-70"
                                      }`}
                                    >
                                      {character.is_active ? (
                                        <span className="shrink-0 rounded-full bg-emerald-900/50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300">
                                          Active
                                        </span>
                                      ) : (
                                        <span className="text-gray-500">·</span>
                                      )}
                                      {linkedEntry ? (
                                        <Link
                                          to={`/campaigns/${id}/wiki/${linkedEntry.id}`}
                                          className={`transition underline decoration-indigo-500/40 hover:text-indigo-300 ${
                                            character.is_active ? "" : "text-gray-400"
                                          }`}
                                        >
                                          {character.name}
                                        </Link>
                                      ) : (
                                        <span className={character.is_active ? "text-indigo-400" : "text-gray-400"}>
                                          {character.name}
                                        </span>
                                      )}
                                      {character.pronouns && <span className="text-gray-500">({character.pronouns})</span>}
                                      {character.heard_as?.length > 0 && (
                                        <span className="text-gray-500 dark:text-gray-600">
                                          also heard as {character.heard_as.join(", ")}
                                        </span>
                                      )}
                                      {character.sheet_url && (
                                        <a
                                          href={character.sheet_url}
                                          target="_blank"
                                          rel="noopener noreferrer"
                                          className="text-gray-500 hover:text-indigo-400 transition"
                                          onClick={(e) => e.stopPropagation()}
                                        >
                                          Sheet ↗
                                        </a>
                                      )}
                                      {canManageCharacters && (
                                        <span className="ml-auto flex items-center gap-2">
                                          {!character.is_active && (
                                            <button
                                              onClick={() => handleActivateCharacter(m.user_id, character)}
                                              disabled={activatingCharacterId === character.id}
                                              aria-label={`Make ${character.name} active`}
                                              className="text-xs text-gray-500 hover:text-emerald-400 transition disabled:opacity-50"
                                            >
                                              {activatingCharacterId === character.id ? "…" : "Make active"}
                                            </button>
                                          )}
                                          <button
                                            onClick={() => startEditCharacter(m.user_id, character)}
                                            aria-label={`Edit ${character.name}`}
                                            className="text-xs text-gray-500 dark:text-gray-500 hover:text-indigo-400 transition"
                                          >
                                            Edit
                                          </button>
                                        </span>
                                      )}
                                    </div>
                                  );
                                })}
                              </div>
                            )}

                            {/* Row 3: character + membership actions */}
                            <div className="mt-0.5 pl-1 flex items-center gap-2 flex-wrap">
                              {canManageCharacters && !isEditingThisMember && (
                                <>
                                  {soleCharacter && (
                                    <button
                                      onClick={() => startEditCharacter(m.user_id, soleCharacter)}
                                      className="text-xs text-gray-500 dark:text-gray-500 hover:text-indigo-400 transition"
                                    >
                                      Edit character
                                    </button>
                                  )}
                                  <button
                                    onClick={() => startAddCharacter(m.user_id)}
                                    className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                                  >
                                    + Add character
                                  </button>
                                </>
                              )}
                              {/* Roles are the owner's to set (#644), their own included. */}
                              {isOwner && (
                                <button
                                  onClick={() => handleRoleChange(m, m.role === "gm" ? "player" : "gm")}
                                  disabled={roleBusyFor === m.user_id}
                                  className="text-xs text-amber-500/90 hover:text-amber-400 transition disabled:opacity-50"
                                >
                                  {m.role === "gm" ? "Remove GM" : "Make GM"}
                                </button>
                              )}
                              {isGm && m.user_id !== user?.id && (
                                <button
                                  onClick={() => startEraseMember(m)}
                                  className="text-xs text-red-500/80 dark:text-red-500/70 hover:text-red-400 transition"
                                >
                                  Erase recordings
                                </button>
                              )}
                              {canRemoveMember(m) && (
                                <button
                                  onClick={() => handleRemoveMember(m.user_id, m.display_name)}
                                  className="text-xs text-gray-500 dark:text-gray-600 hover:text-red-400 transition"
                                >
                                  Remove
                                </button>
                              )}
                            </div>

                            {/* Character add/edit form — shown below the row when active */}
                            {isEditingThisMember && (
                              <form onSubmit={handleSaveCharacter} className="mt-1 space-y-1.5 w-48">
                                <input
                                  autoFocus
                                  placeholder="Character name"
                                  value={characterForm.name}
                                  onChange={(e) => setCharacterForm((f) => ({ ...f, name: e.target.value }))}
                                  className="w-full rounded bg-gray-200 dark:bg-gray-700 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                                />
                                <input
                                  placeholder="Pronouns (e.g. she/her)"
                                  value={characterForm.pronouns}
                                  onChange={(e) => setCharacterForm((f) => ({ ...f, pronouns: e.target.value }))}
                                  className="w-full rounded bg-gray-200 dark:bg-gray-700 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                                />
                                {/* #579 — the transcriber will not be argued out of a common
                                    word it genuinely heard, so the GM states the correction. */}
                                <div>
                                  <input
                                    placeholder="Also heard as (comma-separated)"
                                    value={characterForm.heard_as}
                                    onChange={(e) => setCharacterForm((f) => ({ ...f, heard_as: e.target.value }))}
                                    className="w-full rounded bg-gray-200 dark:bg-gray-700 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                                  />
                                  <p className="mt-0.5 text-[10px] leading-tight text-gray-500 dark:text-gray-600">
                                    Names the transcript gets wrong for this character; each is
                                    corrected to the character&rsquo;s name after transcription.
                                  </p>
                                </div>
                                {/* The sheet and its notes belong to the player, so a GM editing
                                    someone else's character does not get to touch them — the same
                                    split the member PATCH endpoint has always enforced. */}
                                {!(isGm && characterFormFor?.userId !== user?.id) && (
                                  <>
                                    <input
                                      type="url"
                                      placeholder="Sheet URL (optional)"
                                      value={characterForm.sheet_url}
                                      onChange={(e) => setCharacterForm((f) => ({ ...f, sheet_url: e.target.value }))}
                                      className="w-full rounded bg-gray-200 dark:bg-gray-700 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                                    />
                                    <textarea
                                      placeholder="Character notes (optional)"
                                      value={characterForm.sheet_notes}
                                      onChange={(e) => setCharacterForm((f) => ({ ...f, sheet_notes: e.target.value }))}
                                      rows={2}
                                      className="w-full rounded bg-gray-200 dark:bg-gray-700 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500 resize-none"
                                    />
                                  </>
                                )}
                                {/* Only a GM acting on someone else's character may (re)link a wiki
                                    page directly — matches the backend's lore_entry_id restriction. */}
                                {isGm && characterFormFor?.userId !== user?.id && characterFormFor?.characterId && (
                                  <select
                                    value={characterForm.lore_entry_id}
                                    onChange={(e) => handleCharacterFormLoreChange(e.target.value)}
                                    className="w-full rounded bg-gray-200 dark:bg-gray-700 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                                    title="Linked wiki page"
                                  >
                                    <option value="">Create or auto-match from name</option>
                                    {playerCharacterEntries.map((entry) => (
                                      <option key={entry.id} value={entry.id}>{entry.title}</option>
                                    ))}
                                  </select>
                                )}
                                {characterFormError && <p className="text-xs text-red-400">{characterFormError}</p>}
                                <div className="flex items-center gap-2">
                                  <button
                                    type="submit"
                                    disabled={savingCharacter}
                                    className="text-xs text-indigo-400 hover:text-indigo-300 transition disabled:opacity-50"
                                  >
                                    {savingCharacter ? "Saving…" : "Save"}
                                  </button>
                                  <button
                                    type="button"
                                    onClick={cancelCharacterForm}
                                    className="text-xs text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 transition"
                                  >
                                    Cancel
                                  </button>
                                  {characterFormFor?.characterId && (
                                    <button
                                      type="button"
                                      onClick={() => {
                                        const target = characters.find((c) => c.id === characterFormFor.characterId);
                                        if (target) handleDeleteCharacter(m.user_id, target);
                                      }}
                                      disabled={deletingCharacterId === characterFormFor.characterId}
                                      className="ml-auto text-xs text-red-500/80 dark:text-red-500/70 hover:text-red-400 transition disabled:opacity-50"
                                    >
                                      {deletingCharacterId === characterFormFor.characterId ? "…" : "Delete character"}
                                    </button>
                                  )}
                                </div>
                              </form>
                            )}
                          </li>
                        );
                      })}
                    </ul>

                    {isGm && unlinkedMembers.length > 0 && (
                      <div className="mt-3 rounded-lg border border-amber-800/70 bg-amber-950/20 p-3">
                        <div className="flex items-center justify-between gap-3 mb-2">
                          <div>
                            <p className="text-xs font-medium text-amber-300 uppercase tracking-wide">
                              Imported Member Stubs ({unlinkedMembers.length})
                            </p>
                            <p className="text-xs text-amber-200/80 mt-1">
                              These came from an imported campaign and still need account assignment.
                            </p>
                          </div>
                        </div>
                        <div className="space-y-2">
                          {unlinkedMembers.map((stub) => (
                            <div key={stub.id} className="rounded border border-amber-900/60 bg-black/10 px-3 py-2">
                              <div className="flex items-center justify-between gap-3">
                                <div className="min-w-0">
                                  <div className="flex items-center gap-2 flex-wrap">
                                    <span className="text-sm font-medium">{stub.display_name}</span>
                                    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                                      stub.role === "gm" ? "bg-amber-900/60 text-amber-300" : "bg-gray-900 text-gray-300"
                                    }`}>
                                      {stub.role === "gm" ? "GM" : "Player"}
                                    </span>
                                  </div>
                                  {stub.character_name && (
                                    <div className="mt-1 flex items-center gap-1.5 flex-wrap text-xs">
                                      <span className="text-gray-400">as</span>
                                      {stub.character_lore_entry_id ? (
                                        <Link
                                          to={`/campaigns/${id}/wiki/${stub.character_lore_entry_id}`}
                                          className="text-indigo-400 hover:text-indigo-300 transition"
                                        >
                                          {stub.character_name}
                                        </Link>
                                      ) : (
                                        <span className="text-indigo-400">{stub.character_name}</span>
                                      )}
                                      {stub.character_pronouns && <span className="text-gray-500">({stub.character_pronouns})</span>}
                                    </div>
                                  )}
                                  {stub.owner_assignments?.length > 0 && (
                                    <div className="mt-2 flex flex-wrap gap-1.5">
                                      {stub.owner_assignments.map((assignment) => (
                                        <span
                                          key={`${stub.id}-${assignment.lore_entry_id}-${assignment.owner_role}`}
                                          className="rounded-full border border-violet-800 bg-violet-950/40 px-2 py-0.5 text-[10px] text-violet-200"
                                        >
                                          {assignment.owner_role} owner of {assignment.lore_entry_title}
                                        </span>
                                      ))}
                                    </div>
                                  )}
                                </div>
                                <div className="shrink-0">
                                  {assigningStubId === stub.id ? (
                                    <div className="w-56 space-y-2">
                                      <input
                                        autoFocus
                                        type="text"
                                        placeholder="Search users to assign..."
                                        value={stubAssignQuery}
                                        onChange={(e) => handleStubAssignSearch(e.target.value)}
                                        className="w-full rounded border border-amber-800 bg-black/20 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-amber-500"
                                      />
                                      {stubAssignLoading && (
                                        <p className="text-xs text-amber-200/80">Searching…</p>
                                      )}
                                      {!stubAssignLoading && stubAssignResults.length > 0 && (
                                        <ul className="rounded border border-amber-900/60 divide-y divide-amber-950/60">
                                          {stubAssignResults.map((result) => (
                                            <li key={result.user_id}>
                                              <button
                                                onClick={() => handleAssignStub(stub.id, result.user_id)}
                                                disabled={stubAssignSaving}
                                                className="w-full px-2 py-1.5 text-left text-xs hover:bg-amber-950/30 disabled:opacity-50 transition"
                                              >
                                                {result.display_name}
                                              </button>
                                            </li>
                                          ))}
                                        </ul>
                                      )}
                                      {!stubAssignLoading && stubAssignQuery.trim() && stubAssignResults.length === 0 && (
                                        <p className="text-xs text-amber-200/80">No available users found.</p>
                                      )}
                                      <div className="flex gap-2">
                                        <button
                                          type="button"
                                          onClick={cancelAssignStub}
                                          className="text-xs text-gray-400 hover:text-white transition"
                                        >
                                          Cancel
                                        </button>
                                      </div>
                                    </div>
                                  ) : (
                                    <button
                                      onClick={() => startAssignStub(stub.id)}
                                      className="text-xs text-amber-300 hover:text-amber-200 transition"
                                    >
                                      Assign to account
                                    </button>
                                  )}
                                </div>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              ) : (
                /* ── Edit form ─────────────────────────────────────────── */
                <form onSubmit={handleSave} className="p-5 space-y-3">
                  <h3 className="font-medium">Edit Campaign</h3>
                  <input
                    required
                    placeholder="Campaign name"
                    value={editForm.name}
                    onChange={(e) => setEditForm((f) => ({ ...f, name: e.target.value }))}
                    className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                  <GameSystemSelect
                    idPrefix="edit"
                    systems={gameSystems}
                    loading={gameSystemsLoading}
                    systemId={editForm.game_system_id}
                    onSystemIdChange={(gameSystemId) => setEditForm((f) => ({ ...f, game_system_id: gameSystemId }))}
                    freeText={editForm.game_system}
                    onFreeTextChange={(value) => setEditForm((f) => ({ ...f, game_system: value }))}
                    freeTextPlaceholder="Game system"
                  />
                  <textarea
                    placeholder="Description"
                    rows={3}
                    value={editForm.description}
                    onChange={(e) => setEditForm((f) => ({ ...f, description: e.target.value }))}
                    className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
                  />
                  {/* Each route to Discord is tested on its own (#369) — the
                      webhook and the bot channel fail for unrelated reasons,
                      and one working never meant the other did. */}
                  <div>
                    <input
                      placeholder="Discord webhook URL (optional)"
                      value={editForm.discord_webhook_url}
                      onChange={(e) => { setEditForm((f) => ({ ...f, discord_webhook_url: e.target.value })); setTestNotifyStatus((prev) => ({ ...prev, webhook: null })); }}
                      className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    />
                    {editForm.discord_webhook_url?.trim() && (
                      <DiscordTestRow
                        label="Test webhook"
                        busy={testNotifying === "webhook"}
                        disabled={testNotifying !== null}
                        result={testNotifyStatus.webhook}
                        onTest={() => handleCampaignDiscordTest("webhook")}
                      />
                    )}
                  </div>
                  <div>
                    <input
                      type="text"
                      placeholder="Discord Server ID / Guild ID (optional)"
                      value={editForm.guild_id}
                      onChange={(e) => setEditForm((f) => ({ ...f, guild_id: e.target.value || "" }))}
                      className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    />
                    <p className="mt-1 text-xs text-gray-500">Enable bot notifications. Leave blank to use webhook only.</p>
                  </div>
                  <div>
                    <input
                      ref={channelIdInputRef}
                      type="text"
                      inputMode="numeric"
                      pattern="\d{17,20}"
                      aria-label="Bot notification channel ID"
                      title="A Discord channel ID: 17–20 digits, nothing else."
                      placeholder="Bot notification channel ID (optional)"
                      value={editForm.notification_channel_id}
                      onChange={(e) => { setEditForm((f) => ({ ...f, notification_channel_id: e.target.value || "" })); setTestNotifyStatus((prev) => ({ ...prev, channel: null })); }}
                      className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    />
                    {/* Caught before saving, because a malformed ID is not
                        distinguishable from a working one once it is stored. */}
                    {channelIdLooksWrong ? (
                      <p className="mt-1 text-xs text-red-500 dark:text-red-400">
                        A channel ID is 17–20 digits and nothing else.
                      </p>
                    ) : (
                      <p className="mt-1 text-xs text-gray-500">
                        In Discord: Settings → Advanced → Developer Mode, then right-click the channel → Copy Channel ID.
                      </p>
                    )}
                    {editForm.notification_channel_id?.trim() && (
                      <DiscordTestRow
                        label="Test channel"
                        busy={testNotifying === "channel"}
                        disabled={testNotifying !== null}
                        result={testNotifyStatus.channel}
                        onTest={() => handleCampaignDiscordTest("channel")}
                      />
                    )}
                  </div>

                  <div>
                    <label className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Campaign timezone</label>
                    <select
                      ref={timezoneSelectRef}
                      aria-label="Campaign timezone"
                      value={editForm.timezone}
                      onChange={(e) => setEditForm((f) => ({ ...f, timezone: e.target.value }))}
                      className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    >
                      <option value="">— Use server default —</option>
                      {ALL_TIMEZONES.map((tz) => <option key={tz} value={tz}>{tz}</option>)}
                    </select>
                    {!editForm.timezone && (
                      <p className="mt-1 text-xs text-amber-600 dark:text-amber-500/80">
                        No campaign timezone set — session times fall back to each viewer's device timezone. Set one so everyone schedules against the same clock.
                      </p>
                    )}
                  </div>
                  <div>
                    <label className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Reminders (up to 4)</label>
                    <div className="space-y-2">
                      {editForm.reminders.map((r, i) => (
                        <div key={i} className="flex items-center gap-2">
                          <input
                            type="number" min="1"
                            value={r.value}
                            onChange={(e) => setEditForm((f) => { const rows = [...f.reminders]; rows[i] = { ...rows[i], value: e.target.value }; return { ...f, reminders: rows }; })}
                            className="w-20 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                          />
                          <select
                            value={r.unit}
                            onChange={(e) => setEditForm((f) => { const rows = [...f.reminders]; rows[i] = { ...rows[i], unit: e.target.value }; return { ...f, reminders: rows }; })}
                            className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                          >
                            {UNITS.map((u) => <option key={u} value={u}>{u}</option>)}
                          </select>
                          <span className="text-xs text-gray-500">before session</span>
                          <button type="button" onClick={() => setEditForm((f) => ({ ...f, reminders: f.reminders.filter((_, j) => j !== i) }))} className="text-gray-500 dark:text-gray-600 hover:text-red-400 text-sm transition">✕</button>
                        </div>
                      ))}
                      {editForm.reminders.length < MAX_REMINDERS && (
                        <button type="button" onClick={() => setEditForm((f) => ({ ...f, reminders: [...f.reminders, { value: 1, unit: "hours" }] }))} className="text-xs text-indigo-400 hover:text-indigo-300 transition">
                          {editForm.reminders.length >= 3 ? "+ Optional fourth reminder" : "+ Add reminder"}
                        </button>
                      )}
                    </div>
                  </div>
                  <div>
                    <label className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Vote notifications</label>
                    <div className="flex flex-wrap gap-2">
                      {[{ value: "", label: "Disabled" }, { value: "each_vote", label: "On each vote" }, { value: "all_voted", label: "When all voted" }].map((opt) => (
                        <button key={opt.value} type="button"
                          onClick={() => setEditForm((f) => ({ ...f, vote_notification_mode: opt.value }))}
                          className={`rounded-lg px-3 py-1.5 text-xs transition ${editForm.vote_notification_mode === opt.value ? "bg-indigo-600 text-white" : "border border-gray-300 dark:border-gray-700 text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500"}`}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div>
                    <label className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Auto-close voting after (hours, blank = never)</label>
                    <input
                      type="number" min="1" placeholder="e.g. 72"
                      value={editForm.vote_auto_close_hours}
                      onChange={(e) => setEditForm((f) => ({ ...f, vote_auto_close_hours: e.target.value }))}
                      className="w-28 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    />
                  </div>
                  <div>
                    <label className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Minimum players (quorum)</label>
                    <input
                      type="number" min="1" placeholder="e.g. 3"
                      value={editForm.quorum_min_players}
                      onChange={(e) => setEditForm((f) => ({ ...f, quorum_min_players: e.target.value }))}
                      className="w-28 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    />
                    <p className="mt-1 text-xs text-gray-500">
                      Warn the GM when a confirmed session is likely to fall below this many players. Leave blank to disable.
                    </p>
                  </div>
                  <div className="flex items-start gap-3 pt-1">
                    <input
                      id="recap_email_enabled" type="checkbox"
                      checked={editForm.recap_email_enabled}
                      onChange={(e) => setEditForm((f) => ({ ...f, recap_email_enabled: e.target.checked }))}
                      className="mt-0.5 h-4 w-4 rounded border-gray-400 dark:border-gray-600 bg-gray-100 dark:bg-gray-800 text-indigo-500 focus:ring-indigo-500"
                    />
                    <div>
                      <label htmlFor="recap_email_enabled" className="text-sm text-gray-700 dark:text-gray-300 cursor-pointer">Send post-session recap emails</label>
                      <p className="text-xs text-gray-500 mt-0.5">Emails attendees a summary when the bot uploads a transcript (requires user opt-in in profile).</p>
                    </div>
                  </div>
                  <div className="flex items-start gap-3 pt-1">
                    <input
                      id="journal_entry_enabled" type="checkbox"
                      checked={editForm.journal_entry_enabled}
                      onChange={(e) => setEditForm((f) => ({ ...f, journal_entry_enabled: e.target.checked }))}
                      className="mt-0.5 h-4 w-4 rounded border-gray-400 dark:border-gray-600 bg-gray-100 dark:bg-gray-800 text-indigo-500 focus:ring-indigo-500"
                    />
                    <div>
                      <label htmlFor="journal_entry_enabled" className="text-sm text-gray-700 dark:text-gray-300 cursor-pointer">Auto-generate session journal entries</label>
                      <p className="text-xs text-gray-500 mt-0.5">Adds a short paragraph to the campaign journal after each session is approved (requires bot and LLM to be configured).</p>
                    </div>
                  </div>
                  <div className="flex items-start gap-3 pt-1">
                    <input
                      id="players_can_add_loot" type="checkbox"
                      checked={editForm.players_can_add_loot}
                      onChange={(e) => setEditForm((f) => ({ ...f, players_can_add_loot: e.target.checked }))}
                      className="mt-0.5 h-4 w-4 rounded border-gray-400 dark:border-gray-600 bg-gray-100 dark:bg-gray-800 text-indigo-500 focus:ring-indigo-500"
                    />
                    <div>
                      <label htmlFor="players_can_add_loot" className="text-sm text-gray-700 dark:text-gray-300 cursor-pointer">Players can add loot/XP entries</label>
                      <p className="text-xs text-gray-500 mt-0.5">Lets any player record new loot, XP awards, and gold entries in the campaign ledger — GMs can always add and can edit or delete anything; players may only edit or delete entries they created.</p>
                    </div>
                  </div>
                  <div>
                    <label className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Max quotes kept per session</label>
                    <input
                      type="number" min="0" max="20"
                      value={editForm.highlights_max_quotes}
                      onChange={(e) => setEditForm((f) => ({ ...f, highlights_max_quotes: e.target.value }))}
                      className="w-28 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    />
                    <p className="mt-1 text-xs text-gray-500">
                      Caps how many quotes are proposed per session for the campaign's Highlights (0–20).
                    </p>
                  </div>
                  <div className="flex items-start gap-3 pt-1">
                    <input
                      id="highlights_in_discord" type="checkbox"
                      checked={editForm.highlights_in_discord}
                      onChange={(e) => setEditForm((f) => ({ ...f, highlights_in_discord: e.target.checked }))}
                      className="mt-0.5 h-4 w-4 rounded border-gray-400 dark:border-gray-600 bg-gray-100 dark:bg-gray-800 text-indigo-500 focus:ring-indigo-500"
                    />
                    <div>
                      <label htmlFor="highlights_in_discord" className="text-sm text-gray-700 dark:text-gray-300 cursor-pointer">Include a quote in the Discord recap</label>
                      <p className="text-xs text-gray-500 mt-0.5">Echoes the top approved quote from a session to Discord alongside the recap.</p>
                    </div>
                  </div>
                  <div className="flex items-start gap-3 pt-1">
                    <input
                      id="recap_in_reminder" type="checkbox"
                      checked={editForm.recap_in_reminder}
                      onChange={(e) => setEditForm((f) => ({ ...f, recap_in_reminder: e.target.checked }))}
                      className="mt-0.5 h-4 w-4 rounded border-gray-400 dark:border-gray-600 bg-gray-100 dark:bg-gray-800 text-indigo-500 focus:ring-indigo-500"
                    />
                    <div>
                      <label htmlFor="recap_in_reminder" className="text-sm text-gray-700 dark:text-gray-300 cursor-pointer">"Previously on…" recap in reminders</label>
                      <p className="text-xs text-gray-500 mt-0.5">Adds the last session's recap and open quests to the final pre-session Discord reminder. Skipped automatically until a session has been approved.</p>
                    </div>
                  </div>
                  <div>
                    <label htmlFor="attendance_autofill" className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Attendance auto-fill</label>
                    <select
                      id="attendance_autofill"
                      value={editForm.attendance_autofill}
                      onChange={(e) => setEditForm((f) => ({ ...f, attendance_autofill: e.target.value }))}
                      className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    >
                      <option value="propose">Propose for review</option>
                      <option value="auto_apply">Apply automatically</option>
                      <option value="off">Off</option>
                    </select>
                    <p className="mt-1 text-xs text-gray-500">
                      Uses recorded speakers to suggest session attendance. "Apply automatically" never overwrites attendance you've already set manually.
                    </p>
                  </div>
                  <div>
                    <label htmlFor="transcription_language" className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Spoken language</label>
                    <select
                      id="transcription_language"
                      value={editForm.transcription_language}
                      onChange={(e) => setEditForm((f) => ({ ...f, transcription_language: e.target.value }))}
                      className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    >
                      <option value="">Detect automatically</option>
                      {transcriptionLanguages.map((l) => (
                        <option key={l.code} value={l.code}>{l.name}</option>
                      ))}
                    </select>
                    <p className="mt-1 text-xs text-gray-500">
                      The language your table speaks. Detection reads the longest stretch of speech in each session and is usually right — but it works from the audio, so a session where everyone is brief can be guessed wrong. Setting this removes the guess.
                    </p>
                  </div>
                  <div>
                    <label className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Campaign story narrative style</label>
                    <input
                      type="text"
                      list="narrative-style-presets"
                      value={editForm.narrative_style}
                      onChange={(e) => setEditForm((f) => ({ ...f, narrative_style: e.target.value }))}
                      placeholder="e.g. epic fantasy prose"
                      className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    />
                    <datalist id="narrative-style-presets">
                      {["epic fantasy prose", "neutral chronicle", "in-world historian", "bardic tale", "newspaper report"].map((s) => (
                        <option key={s} value={s} />
                      ))}
                    </datalist>
                    <p className="text-xs text-gray-500 mt-0.5">Sets the tone used when auto-generating the campaign story. Leave blank for the default (epic fantasy prose).</p>
                  </div>
                  <div className="space-y-3 pt-1">
                    <p className="text-xs font-medium text-gray-600 dark:text-gray-400">Data retention overrides</p>
                    <p className="text-xs text-gray-500">Leave as default to use the instance-wide policy.</p>
                    <div>
                      <label htmlFor="audio_retention_mode" className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Audio retention</label>
                      <select
                        id="audio_retention_mode"
                        value={editForm.audio_retention_mode ?? ""}
                        onChange={(e) => setEditForm((f) => ({ ...f, audio_retention_mode: e.target.value || null }))}
                        className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      >
                        <option value="">Use instance default</option>
                        <option value="trash_after_processing">Move to trash after processing</option>
                        <option value="retain_days">Keep for N days</option>
                        <option value="retain_indefinitely">Keep indefinitely</option>
                      </select>
                      {editForm.audio_retention_mode === "retain_days" && (
                        <input
                          type="number" min="1" placeholder="Days"
                          value={editForm.audio_retention_days ?? ""}
                          onChange={(e) => setEditForm((f) => ({ ...f, audio_retention_days: e.target.value }))}
                          className="mt-2 w-28 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                        />
                      )}
                    </div>
                    <div>
                      <label htmlFor="transcript_retention_mode" className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Transcript retention</label>
                      <select
                        id="transcript_retention_mode"
                        value={editForm.transcript_retention_mode ?? ""}
                        onChange={(e) => setEditForm((f) => ({ ...f, transcript_retention_mode: e.target.value || null }))}
                        className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      >
                        <option value="">Use instance default</option>
                        <option value="retain_indefinitely">Keep indefinitely</option>
                        <option value="retain_months">Keep for N months</option>
                      </select>
                      {editForm.transcript_retention_mode === "retain_months" && (
                        <input
                          type="number" min="1" placeholder="Months"
                          value={editForm.transcript_retention_months ?? ""}
                          onChange={(e) => setEditForm((f) => ({ ...f, transcript_retention_months: e.target.value }))}
                          className="mt-2 w-28 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                        />
                      )}
                    </div>
                  </div>
                  {editError && <p className="text-sm text-red-400">{editError}</p>}
                  <div className="flex gap-2 justify-end">
                    <button type="button" onClick={() => setEditing(false)} className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition">Cancel</button>
                    <button type="submit" disabled={saving} className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition">
                      {saving ? "Saving…" : "Save"}
                    </button>
                  </div>
                </form>
              )}
            </section>

            {isGm && aiOverridesAllowed && (
              <CampaignAiSettings campaignId={id} enabled={aiOverridesAllowed} />
            )}

            <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4 space-y-3">
              <div className="flex items-center justify-between gap-3">
                <h3 className="font-semibold text-sm text-gray-700 dark:text-gray-300 uppercase tracking-wide">
                  Session Search
                </h3>
                {sessionSearchResults.length > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      setSessionSearchQuery("");
                      setSessionSearchResults([]);
                      setSessionSearchError(null);
                      setSessionSearchHasRun(false);
                    }}
                    className="text-xs text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 transition"
                  >
                    Clear
                  </button>
                )}
              </div>
              <form onSubmit={handleSessionSearch} className="space-y-2">
                <input
                  type="search"
                  minLength={2}
                  value={sessionSearchQuery}
                  onChange={(e) => setSessionSearchQuery(e.target.value)}
                  placeholder="Search summaries"
                  className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
                <div className="flex items-center justify-between gap-3">
                  {isGm ? (
                    <label className="flex items-center gap-2 text-xs text-gray-600 dark:text-gray-400">
                      <input
                        type="checkbox"
                        checked={includeTranscriptSearch}
                        onChange={(e) => setIncludeTranscriptSearch(e.target.checked)}
                        className="h-3.5 w-3.5 rounded border-gray-400 dark:border-gray-600 bg-gray-100 dark:bg-gray-800 text-indigo-500 focus:ring-indigo-500"
                      />
                      Include transcripts
                    </label>
                  ) : (
                    <span className="text-xs text-gray-500">Summaries only</span>
                  )}
                  <button
                    type="submit"
                    disabled={sessionSearchLoading || sessionSearchQuery.trim().length < 2}
                    className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                  >
                    {sessionSearchLoading ? "Searching..." : "Search"}
                  </button>
                </div>
              </form>
              {sessionSearchError && (
                <p className="text-xs text-red-400">{sessionSearchError}</p>
              )}
              {sessionSearchResults.length > 0 && (
                <div className="space-y-2">
                  {sessionSearchResults.map((result) => (
                    <Link
                      key={result.session_id}
                      to={`/sessions/${result.session_id}`}
                      className="block rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 px-3 py-2 hover:border-indigo-500/70 transition"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <p className="truncate text-sm font-medium">
                          {result.session_title || "Untitled Session"}
                        </p>
                        {result.occurred_at && (
                          <span className="shrink-0 text-xs text-gray-500">
                            {fmtDate(result.occurred_at, campaign?.timezone)}
                          </span>
                        )}
                      </div>
                      <p className="mt-1 line-clamp-3 text-xs leading-relaxed text-gray-600 dark:text-gray-400">
                        {renderSearchSnippet(result.snippet)}
                      </p>
                    </Link>
                  ))}
                </div>
              )}
              {!sessionSearchLoading && sessionSearchHasRun && sessionSearchResults.length === 0 && (
                <p className="text-xs text-gray-500">No matching sessions.</p>
              )}
            </section>

            {/* ── Stat conversion wizard (#145) — GM-only, linked systems ────── */}
            {isGm && campaign.game_system_ref && (
              <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4 space-y-3">
                <div>
                  <h3 className="font-semibold text-sm text-gray-700 dark:text-gray-300 uppercase tracking-wide">
                    Stat conversion
                  </h3>
                  <p className="mt-1 text-xs text-gray-500">
                    Step 1 — link a game system (done: <strong>{campaign.game_system_ref.short_name}</strong>).
                    Step 2 — convert an NPC or creature below to map its existing text into a{" "}
                    {campaign.game_system_ref.short_name} stat block. You review the proposed
                    stats before anything is saved; the article's prose is left unchanged.
                  </p>
                </div>
                {convertQueueError && <p className="text-xs text-red-400">{convertQueueError}</p>}
                {convertQueueLoading || convertQueue === null ? (
                  <p className="text-xs text-gray-500">Loading…</p>
                ) : convertQueue.length === 0 ? (
                  <p className="text-xs text-gray-500">No entries need conversion.</p>
                ) : (
                  <div className="space-y-2">
                    {convertQueue.map((item) => (
                      <div
                        key={item.id}
                        className="flex items-center justify-between gap-2 rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 px-3 py-2"
                      >
                        <div className="flex min-w-0 items-center gap-2">
                          <LoreTypeBadge type={item.entry_type} />
                          <span className="truncate text-sm font-medium">{item.title}</span>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleConvertEntry(item.id)}
                          disabled={convertStartingId === item.id}
                          className="shrink-0 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                        >
                          {convertStartingId === item.id ? "Starting…" : "Convert"}
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            )}

            {/* ── Content packs (#553) — GM-only, this campaign's own ────────── */}
            {isGm && (
              <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4">
                <ContentPacks
                  scope="campaign"
                  campaignId={id}
                  // Disable and enable are admin routes on purpose — they are
                  // the answer to a rightsholder's notice, which the host
                  // answers, not the GM. A GM who is also an admin gets them.
                  isAdmin={Boolean(user?.is_admin)}
                  importerNames={memberNames}
                />
              </section>
            )}

          </div>
          {/* ══ END LEFT RAIL ════════════════════════════════════════════════ */}

          {/* ══ MAIN COLUMN: Sessions + Journal/Wiki ════════════════════════ */}
          <div className="min-w-0 space-y-5">

            {/* ── Panel 2: Sessions (tabbed) ─────────────────────────────────── */}
            <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 overflow-hidden">
              {/* Tab bar + new session button */}
              <div className="flex items-center justify-between border-b border-gray-200 dark:border-gray-800 px-4">
                <div className="flex">
                  <TabBtn active={sessionTab === "upcoming"} onClick={() => setSessionTab("upcoming")}>
                    Upcoming ({upcomingSessions.length})
                  </TabBtn>
                  <TabBtn active={sessionTab === "completed"} onClick={() => setSessionTab("completed")}>
                    Completed ({completedSessions.length})
                  </TabBtn>
                  {isGm && (
                    <TabBtn active={sessionTab === "cancelled"} onClick={() => setSessionTab("cancelled")}>
                      Cancelled ({cancelledSessions.length})
                    </TabBtn>
                  )}
                </div>
                {isGm && (
                  <button
                    onClick={() => { setShowNewSession((v) => !v); setSessionTab("upcoming"); setSeriesSuccess(null); }}
                    className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 transition my-2"
                  >
                    {showNewSession ? "Cancel" : "+ New Session"}
                  </button>
                )}
              </div>

              <div className="p-4 space-y-3">
                {seriesSuccess && (
                  <p className="rounded-lg bg-green-900/30 border border-green-800 px-3 py-2 text-sm text-green-300">
                    {seriesSuccess}
                  </p>
                )}
                {/* New-session form */}
                {showNewSession && sessionTab === "upcoming" && (
                  <form
                    ref={newSessionRef}
                    onSubmit={makeRecurring ? handleCreateSeries : handleCreateSession}
                    className="rounded-xl border border-gray-300 dark:border-gray-700 bg-gray-200/40 dark:bg-gray-800/50 p-4 space-y-3"
                  >
                    <h4 className="font-medium text-sm">New Session</h4>
                    <input
                      placeholder={makeRecurring ? "Title template (optional)" : "Title (optional)"}
                      value={sessionForm.title}
                      onChange={(e) => setSessionForm((f) => ({ ...f, title: e.target.value }))}
                      className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    />
                    {!makeRecurring && (
                      <TitleSuggestions
                        campaignId={id}
                        isGm={isGm}
                        onSelect={(title) => setSessionForm((f) => ({ ...f, title }))}
                      />
                    )}
                    {!makeRecurring && (
                      <textarea
                        placeholder="Description (optional)"
                        rows={2}
                        value={sessionForm.description}
                        onChange={(e) => setSessionForm((f) => ({ ...f, description: e.target.value }))}
                        className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
                      />
                    )}
                    <div>
                      <label className="text-xs text-gray-600 dark:text-gray-400 mb-1.5 block">Scheduling mode</label>
                      <div className="flex flex-wrap gap-2">
                        {[{ value: "vote", label: "Vote (2–5 slots)" }, { value: "direct", label: "Direct" }, { value: "tentative", label: "Tentative" }].map((opt) => (
                          <button
                            key={opt.value} type="button"
                            onClick={() => {
                              setSessionForm((f) => ({ ...f, scheduling_mode: opt.value, times: opt.value === "vote" ? ["", ""] : [""] }));
                              if (opt.value !== "direct") setMakeRecurring(false);
                            }}
                            className={`rounded-lg px-3 py-1.5 text-xs transition ${sessionForm.scheduling_mode === opt.value ? "bg-indigo-600 text-white" : "border border-gray-300 dark:border-gray-700 text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500"}`}
                          >
                            {opt.label}
                          </button>
                        ))}
                      </div>
                    </div>
                    {sessionForm.scheduling_mode === "direct" && (
                      <label className="flex items-center gap-2 text-xs text-gray-600 dark:text-gray-400">
                        <input
                          type="checkbox"
                          checked={makeRecurring}
                          onChange={(e) => { setMakeRecurring(e.target.checked); setSessionError(null); }}
                          className="h-3.5 w-3.5 rounded border-gray-400 dark:border-gray-600 bg-gray-100 dark:bg-gray-800 text-indigo-500 focus:ring-indigo-500"
                        />
                        Make this a recurring series
                      </label>
                    )}
                    {!makeRecurring && (
                      <div className="space-y-2">
                        <label className="text-xs text-gray-600 dark:text-gray-400 block">
                          {sessionForm.scheduling_mode === "vote" ? "Proposed times" : "Session time"}
                          <span className="ml-1 font-normal text-gray-500 dark:text-gray-500">
                            — {campaign?.timezone ? `campaign time (${campaign.timezone})` : "your device's timezone"}
                          </span>
                        </label>
                        {sessionForm.times.slice(0, sessionTimeCount).map((t, idx) => (
                          <div key={idx} className="flex items-center gap-2 flex-wrap">
                            <DateTimePicker value={t} onChange={(v) => setTime(idx, v)} />
                            {sessionForm.scheduling_mode === "vote" && sessionForm.times.length > 2 && (
                              <button type="button" onClick={() => removeTimeSlot(idx)} className="text-gray-500 dark:text-gray-600 hover:text-red-400 text-xs transition">✕</button>
                            )}
                            {sessionTimeConflicts[idx]?.length > 0 && (
                              <span
                                className="text-xs font-medium text-amber-500 dark:text-amber-400"
                                title={`Likely unavailable: ${sessionTimeConflicts[idx].join(", ")}`}
                              >
                                ⚠ {sessionTimeConflicts[idx].length} unavailable
                              </span>
                            )}
                          </div>
                        ))}
                        {sessionForm.scheduling_mode === "vote" && sessionForm.times.length < 5 && (
                          <button type="button" onClick={addTimeSlot} className="text-xs text-indigo-400 hover:text-indigo-300 transition">+ Add time slot</button>
                        )}
                      </div>
                    )}
                    {makeRecurring && (
                      <div className="space-y-3 rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-100/50 dark:bg-gray-900/50 p-3">
                        <p className="text-xs text-gray-500 dark:text-gray-500">
                          The series generates sessions on this schedule automatically — no need to create them one by one.
                        </p>
                        <div>
                          <label className="text-xs text-gray-600 dark:text-gray-400 mb-1.5 block">Cadence</label>
                          <div className="flex flex-wrap gap-2">
                            {CADENCE_OPTIONS.map((opt) => (
                              <button
                                key={opt.value} type="button"
                                onClick={() => setSeriesForm((f) => ({ ...f, cadence: opt.value }))}
                                className={`rounded-lg px-3 py-1.5 text-xs transition ${seriesForm.cadence === opt.value ? "bg-indigo-600 text-white" : "border border-gray-300 dark:border-gray-700 text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500"}`}
                              >
                                {opt.label}
                              </button>
                            ))}
                          </div>
                        </div>
                        <div className="flex flex-wrap items-end gap-3">
                          <div>
                            <label htmlFor="series-weekday" className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Weekday</label>
                            <select
                              id="series-weekday"
                              value={seriesForm.weekday}
                              onChange={(e) => setSeriesForm((f) => ({ ...f, weekday: Number(e.target.value) }))}
                              className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                            >
                              {WEEKDAYS.map((label, idx) => (
                                <option key={label} value={idx}>{label}</option>
                              ))}
                            </select>
                          </div>
                          <div>
                            <label htmlFor="series-time" className="text-xs text-gray-600 dark:text-gray-400 block mb-1">
                              Time
                              <span className="ml-1 font-normal text-gray-500 dark:text-gray-500">
                                — {campaign?.timezone ? `campaign time (${campaign.timezone})` : "your device's timezone"}
                              </span>
                            </label>
                            <input
                              id="series-time"
                              type="time"
                              value={seriesForm.time_of_day}
                              onChange={(e) => setSeriesForm((f) => ({ ...f, time_of_day: e.target.value }))}
                              className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                            />
                          </div>
                          <div>
                            <label htmlFor="series-duration" className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Duration (minutes)</label>
                            <input
                              id="series-duration"
                              type="number" min="1"
                              value={seriesForm.default_duration_minutes}
                              onChange={(e) => setSeriesForm((f) => ({ ...f, default_duration_minutes: e.target.value }))}
                              className="w-28 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                            />
                          </div>
                        </div>
                        <div>
                          <label htmlFor="series-start-date" className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Start date</label>
                          <input
                            id="series-start-date"
                            type="date"
                            value={seriesForm.start_date}
                            onChange={(e) => setSeriesForm((f) => ({ ...f, start_date: e.target.value }))}
                            className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                          />
                        </div>
                        <div>
                          <label className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Ends</label>
                          <div className="flex flex-wrap items-center gap-2">
                            {[{ value: "open", label: "Open-ended" }, { value: "until", label: "On a date" }, { value: "count", label: "After N occurrences" }].map((opt) => (
                              <button
                                key={opt.value} type="button"
                                onClick={() => setSeriesForm((f) => ({ ...f, endMode: opt.value }))}
                                className={`rounded-lg px-3 py-1 text-xs transition ${seriesForm.endMode === opt.value ? "bg-indigo-600 text-white" : "border border-gray-300 dark:border-gray-700 text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500"}`}
                              >
                                {opt.label}
                              </button>
                            ))}
                          </div>
                          {seriesForm.endMode === "until" && (
                            <input
                              type="date"
                              value={seriesForm.until_date}
                              onChange={(e) => setSeriesForm((f) => ({ ...f, until_date: e.target.value }))}
                              className="mt-2 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                            />
                          )}
                          {seriesForm.endMode === "count" && (
                            <input
                              type="number" min="1"
                              value={seriesForm.count}
                              onChange={(e) => setSeriesForm((f) => ({ ...f, count: e.target.value }))}
                              className="mt-2 w-24 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                            />
                          )}
                        </div>
                      </div>
                    )}
                    {sessionError && <p className="text-sm text-red-400">{sessionError}</p>}
                    <div className="flex gap-2 justify-end">
                      <button type="button" onClick={() => { setShowNewSession(false); resetSessionForm(); setSessionError(null); }} className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition">Cancel</button>
                      <button type="submit" disabled={creatingSession} className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition">
                        {creatingSession ? "Creating…" : makeRecurring ? "Create Series" : "Create Session"}
                      </button>
                    </div>
                  </form>
                )}

                {/* Session list */}
                {(() => {
                  const list = sessionTab === "upcoming" ? upcomingSessions
                    : sessionTab === "completed" ? completedSessions
                    : cancelledSessions;
                  if (list.length === 0 && !showNewSession) {
                    return (
                      <p className="text-sm text-gray-500 dark:text-gray-600 py-4 text-center">
                        {sessionTab === "upcoming"
                          ? isGm ? "No upcoming sessions. Create one above." : "No upcoming sessions."
                          : sessionTab === "completed" ? "No completed sessions yet."
                          : "No cancelled sessions."}
                      </p>
                    );
                  }
                  return (
                    <ul className="space-y-2">
                      {list.map((s) => (
                        <li key={s.id} className="flex items-center gap-2">
                          <Link
                            to={`/sessions/${s.id}`}
                            className="flex-1 flex items-center justify-between rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 px-4 py-3 hover:border-gray-300 dark:hover:border-gray-700 transition min-w-0"
                          >
                            <div className="min-w-0">
                              <p className="font-medium text-sm truncate">{s.title ?? "Untitled Session"}</p>
                              {s.confirmed_time ? (
                                <p className="text-xs text-gray-600 dark:text-gray-400 mt-0.5">{fmt(s.confirmed_time, campaign?.timezone)}</p>
                              ) : (
                                <p className="text-xs text-gray-500 mt-0.5">{MODE_LABELS[s.scheduling_mode] ?? s.scheduling_mode}</p>
                              )}
                            </div>
                            <span className={`ml-3 shrink-0 rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_CLASSES[s.status] ?? "bg-gray-200 dark:bg-gray-800 text-gray-600 dark:text-gray-400"}`}>
                              {s.status === "in_progress" ? "In Progress" : s.status}
                            </span>
                          </Link>
                          {/* Prep, carrying the session with it (#374). The
                              campaign-level Prep link opened a picker that had
                              already chosen a session, usually the wrong one. */}
                          {sessionTab === "upcoming" && isGm && (
                            <Link
                              to={`/campaigns/${id}/planning?tool=session_prep&session=${s.id}`}
                              title="Open Prep for this session"
                              // Named per row, so a screen reader (and a test)
                              // can tell these apart from each other and from
                              // the campaign-wide Prep link above.
                              aria-label={`Prep ${s.title ?? "this session"}`}
                              className="rounded-lg bg-indigo-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 transition shrink-0"
                            >
                              Prep
                            </Link>
                          )}
                          {sessionTab === "upcoming" && isGm && s.status === "in_progress" && (
                            <button
                              onClick={() => handleEndSession(s.id)}
                              title="Mark this session as completed"
                              className="rounded-lg border border-amber-700 px-2.5 py-1.5 text-xs text-amber-400 hover:bg-amber-900/40 transition shrink-0"
                            >
                              End session
                            </button>
                          )}
                          {sessionTab === "completed" && isGm && (
                            <button
                              onClick={() => handleUncompleteSession(s.id)}
                              title="Reopen this session — undoes marking it completed"
                              className="text-xs text-gray-500 hover:text-gray-300 transition shrink-0"
                            >
                              Undo complete
                            </button>
                          )}
                          {sessionTab === "cancelled" && isGm && (
                            <div className="flex items-center gap-1.5 shrink-0">
                              <button
                                onClick={() => reuseAsNewSession(s)}
                                title="Pre-fill a new session with this session's title and description"
                                className="rounded-lg border border-gray-300 dark:border-gray-700 px-2.5 py-1.5 text-xs text-gray-600 dark:text-gray-400 hover:border-indigo-600 hover:text-indigo-400 transition"
                              >
                                Reuse
                              </button>
                              <button
                                onClick={() => handleOpenMergeNotes(s)}
                                title="Copy GM notes from this cancelled session into another session"
                                className="rounded-lg border border-gray-300 dark:border-gray-700 px-2.5 py-1.5 text-xs text-gray-600 dark:text-gray-400 hover:border-indigo-600 hover:text-indigo-400 transition"
                              >
                                Merge notes
                              </button>
                              <button
                                onClick={() => handleUncancelSession(s.id)}
                                title="Reinstate this session — undoes cancelling it"
                                className="text-xs text-gray-500 hover:text-gray-300 transition"
                              >
                                Reinstate
                              </button>
                            </div>
                          )}
                        </li>
                      ))}
                    </ul>
                  );
                })()}
                {sessions.length < sessionsTotal && (
                  <div className="mt-3 text-center">
                    <button
                      type="button"
                      onClick={loadMoreSessions}
                      disabled={loadingMoreSessions}
                      className="rounded-lg border border-gray-300 dark:border-gray-700 px-4 py-1.5 text-sm text-gray-600 dark:text-gray-400 hover:border-indigo-600 hover:text-indigo-400 transition disabled:opacity-50"
                    >
                      {loadingMoreSessions ? "Loading…" : `Load more (${sessions.length} of ${sessionsTotal})`}
                    </button>
                  </div>
                )}
              </div>
            </section>

            {/* ── Recurring series (GM only) ────────────────────────────────── */}
            {isGm && <SeriesManager campaignId={id} isGm={isGm} timezone={campaign?.timezone} />}

            {/* ── Quest log (#115) — player-visible view of GM's plot threads ── */}
            <QuestLog campaignId={id} />

            {/* ── Loot ledger + XP / gold tracking (#112) ───────────────────── */}
            <LootLedger
              campaignId={id}
              members={members}
              isGm={isGm}
              playersCanAddLoot={campaign.players_can_add_loot}
            />

            {/* ── Panel 3: Journal | Wiki (tabbed) ──────────────────────────── */}
            <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 overflow-hidden">
              <div className="flex items-center justify-between border-b border-gray-200 dark:border-gray-800 px-4">
                <div className="flex">
                  <TabBtn active={true} onClick={() => {}}>
                    Campaign Journal
                  </TabBtn>
                  {/* An in-app link, in this tab: it is styled as a tab beside
                      the journal, and opening a new window from it broke the
                      back button for the whole wiki subtree (#378). */}
                  <TabLink to={`/campaigns/${id}/wiki`}>
                    {WIKI}
                    {isGm && pendingSuggestions > 0 && (
                      <span className="ml-1.5 rounded-full bg-amber-600 px-1.5 py-0.5 text-xs text-white leading-none">
                        {pendingSuggestions}
                      </span>
                    )}
                  </TabLink>
                </div>
                <div className="flex items-center gap-2 my-2">
                  <Link
                    to={`/campaigns/${id}/highlights`}
                    className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs font-medium hover:bg-gray-100 dark:hover:bg-gray-800 transition"
                  >
                    {HIGHLIGHTS}
                  </Link>
                  {isGm && (
                    <Link
                      to={`/campaigns/${id}/planning`}
                      className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs font-medium hover:bg-gray-100 dark:hover:bg-gray-800 transition"
                    >
                      {PREP}
                    </Link>
                  )}
                </div>
              </div>

              <div className="p-4">
                {/* ── Journal tab ── */}
                {notes.length === 0 ? (
                  <div className="py-6 text-center">
                    <p className="text-sm text-gray-500">No notes written yet.</p>
                    <p className="text-xs text-gray-600 mt-1">Write notes on individual sessions to build your journal.</p>
                  </div>
                ) : (
                  <div className="space-y-4">
                    {notes.map((entry) => (
                      <article key={entry.session_id} className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-100/50 dark:bg-gray-900/50 p-4">
                        <div className="mb-3">
                          <Link to={`/sessions/${entry.session_id}`} className="font-medium text-sm hover:text-indigo-400 transition">
                            {entry.session_title ?? "Untitled Session"}
                          </Link>
                          {entry.confirmed_time && (
                            <p className="text-xs text-gray-500 dark:text-gray-500 mt-0.5">{fmtDate(entry.confirmed_time, campaign?.timezone)}</p>
                          )}
                        </div>
                        {entry.my_notes?.length > 0 && (
                          <div className="mb-3 space-y-2">
                            <p className="text-xs text-gray-500 dark:text-gray-500 font-medium uppercase tracking-wide">My Notes</p>
                            {entry.my_notes.map((note, i) => (
                              <p key={i} className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{note}</p>
                            ))}
                          </div>
                        )}
                        {entry.gm_public_notes?.length > 0 && (
                          <div className={entry.my_notes?.length > 0 ? "mt-3 pt-3 border-t border-gray-200 dark:border-gray-800" : ""}>
                            <p className="text-xs text-amber-500 font-medium uppercase tracking-wide mb-1">GM Notes</p>
                            {/* Attributed when there is more than one — co-GM
                                campaigns are supported, and this journal used
                                to 500 outright for them (#411). */}
                            {entry.gm_public_notes.map((note, i) => (
                              <div key={i} className={i > 0 ? "mt-2" : ""}>
                                {entry.gm_public_notes.length > 1 && (
                                  <p className="text-xs text-gray-500 dark:text-gray-500">{note.author}</p>
                                )}
                                <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{note.content}</p>
                              </div>
                            ))}
                          </div>
                        )}
                      </article>
                    ))}
                  </div>
                )}

                <div className="mt-4">
                  <div className="space-y-4">
                    {/* Suggested wiki updates — a summary row, not a second
                        queue (#375). The full queue lives on the wiki's
                        proposals page; the copy that used to sit here showed
                        only entry suggestions (never relationships), truncated
                        every body to three lines, and vanished entirely when
                        the queue was empty — which is exactly when a GM
                        wondering where suggestions had gone needed to see it.
                        Now it is always here, and always says which of the
                        three things is true. */}
                    {isGm && (
                      <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-100/50 dark:bg-gray-900/50 px-4 py-3 flex items-center justify-between gap-3 flex-wrap">
                        {proposalsError ? (
                          <p className="text-sm text-amber-600 dark:text-amber-400">{proposalsError}</p>
                        ) : pendingSuggestions > 0 ? (
                          <p className="text-sm text-gray-800 dark:text-gray-200">
                            {`${pendingSuggestions} ${SUGGESTED_WIKI_UPDATES.toLowerCase()}`}
                          </p>
                        ) : (
                          <p className="text-sm text-gray-500">No pending suggestions</p>
                        )}
                        <Link
                          to={`/campaigns/${id}/wiki/proposals`}
                          className="shrink-0 rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs font-medium hover:bg-gray-100 dark:hover:bg-gray-800 transition"
                        >
                          Review
                        </Link>
                      </div>
                    )}

                    <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-100/50 dark:bg-gray-900/50 p-5">
                      <div className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
                        <div className="space-y-2">
                          <h4 className="text-sm font-semibold text-gray-900 dark:text-white">Enter the full wiki workspace</h4>
                          <p className="text-sm text-gray-600 dark:text-gray-400 max-w-2xl">
                            Article browsing lives in the dedicated wiki now. Open the full wiki to move through categories,
                            jump between articles, and read the campaign story without the old dashboard list view.
                          </p>
                          <p className="text-xs text-gray-500 dark:text-gray-500">
                            {loreEntries.length === 0
                              ? "No wiki articles have been published yet."
                              : `${loreEntries.length} wiki article${loreEntries.length === 1 ? "" : "s"} available.`}
                          </p>
                        </div>
                        <Link
                          to={`/campaigns/${id}/wiki`}
                          className="shrink-0 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 transition"
                        >
                          Open wiki
                        </Link>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </section>

          </div>
          {/* ══ END MAIN COLUMN ══════════════════════════════════════════════ */}

          <div className="space-y-3 lg:col-span-2 xl:col-span-1 xl:sticky xl:top-6">
            <div className="flex items-center justify-between">
              <h3 className="font-semibold text-sm text-gray-700 dark:text-gray-300 uppercase tracking-wide">Milestones</h3>
              {isGm && !showNewMilestone && (
                <button
                  onClick={() => setShowNewMilestone(true)}
                  className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition"
                >
                  + Add
                </button>
              )}
            </div>

            {milestoneError && <p className="text-sm text-red-400">{milestoneError}</p>}

            {showNewMilestone && isGm && (
              <form
                onSubmit={handleCreateMilestone}
                className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4 space-y-3"
              >
                <h4 className="font-medium text-sm">New Milestone</h4>
                <input
                  required
                  placeholder="Title"
                  value={milestoneForm.title}
                  onChange={(e) => setMilestoneForm((f) => ({ ...f, title: e.target.value }))}
                  className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
                <textarea
                  placeholder="Description (optional)"
                  rows={2}
                  value={milestoneForm.description}
                  onChange={(e) => setMilestoneForm((f) => ({ ...f, description: e.target.value }))}
                  className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
                />
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Linked session</label>
                    <select
                      value={milestoneForm.session_id}
                      onChange={(e) => setMilestoneForm((f) => ({ ...f, session_id: e.target.value }))}
                      className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    >
                      <option value="">— None —</option>
                      {sessions.map((s) => <option key={s.id} value={s.id}>{s.title ?? "Untitled Session"}</option>)}
                    </select>
                  </div>
                  <div>
                    <label className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Date</label>
                    <input
                      type="date"
                      value={milestoneForm.milestone_date}
                      onChange={(e) => setMilestoneForm((f) => ({ ...f, milestone_date: e.target.value }))}
                      className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    />
                  </div>
                </div>
                <div>
                  <label className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Icon (optional)</label>
                  <div className="flex flex-wrap gap-1.5">
                    <button
                      type="button"
                      onClick={() => setMilestoneForm((f) => ({ ...f, icon: "" }))}
                      className={`rounded-lg border px-2 py-1 text-xs transition ${!milestoneForm.icon ? "border-indigo-600 bg-indigo-600 text-white" : "border-gray-300 dark:border-gray-700 hover:border-gray-400 dark:hover:border-gray-500"}`}
                    >
                      None
                    </button>
                    {MILESTONE_ICONS.map((ic) => (
                      <button
                        key={ic.key}
                        type="button"
                        title={ic.label}
                        onClick={() => setMilestoneForm((f) => ({ ...f, icon: ic.key }))}
                        className={`rounded-lg border px-2 py-1 text-sm transition ${milestoneForm.icon === ic.key ? "border-indigo-600 bg-indigo-600" : "border-gray-300 dark:border-gray-700 hover:border-gray-400 dark:hover:border-gray-500"}`}
                      >
                        {ic.emoji}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="flex gap-2 justify-end">
                  <button type="button" onClick={() => { setShowNewMilestone(false); setMilestoneForm({ title: "", description: "", session_id: "", milestone_date: "", icon: "" }); }} className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition">Cancel</button>
                  <button type="submit" disabled={savingMilestone} className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition">
                    {savingMilestone ? "Adding…" : "Add"}
                  </button>
                </div>
              </form>
            )}

            {milestones.length === 0 && !showNewMilestone && (
              <p className="text-sm text-gray-500 dark:text-gray-600 text-center py-4">
                {isGm ? "No milestones yet. Add one to track key events." : "No milestones yet."}
              </p>
            )}

            {/* Timeline */}
            {milestones.length > 0 && (
              <div className="relative">
                {/* Vertical connecting line */}
                <div className="absolute left-3 top-4 bottom-4 w-px bg-gray-200 dark:bg-gray-800" />

                <div className="space-y-0">
                  {milestones.map((m) =>
                    editingMilestone === m.id ? (
                      <form
                        key={m.id}
                        onSubmit={(e) => handleUpdateMilestone(e, m.id)}
                        className="relative mb-3 ml-9 rounded-xl border border-indigo-900/50 bg-gray-50 dark:bg-gray-900 p-3 space-y-2"
                      >
                        <input
                          required
                          value={editMilestoneForm.title}
                          onChange={(e) => setEditMilestoneForm((f) => ({ ...f, title: e.target.value }))}
                          className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                        />
                        <textarea
                          placeholder="Description (optional)"
                          rows={2}
                          value={editMilestoneForm.description ?? ""}
                          onChange={(e) => setEditMilestoneForm((f) => ({ ...f, description: e.target.value }))}
                          className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
                        />
                        <div className="grid grid-cols-2 gap-2">
                          <select
                            value={editMilestoneForm.session_id ?? ""}
                            onChange={(e) => setEditMilestoneForm((f) => ({ ...f, session_id: e.target.value }))}
                            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-2 text-xs text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                          >
                            <option value="">— No session —</option>
                            {sessions.map((s) => <option key={s.id} value={s.id}>{s.title ?? "Untitled"}</option>)}
                          </select>
                          <input
                            type="date"
                            value={editMilestoneForm.milestone_date ?? ""}
                            onChange={(e) => setEditMilestoneForm((f) => ({ ...f, milestone_date: e.target.value }))}
                            className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-2 text-xs text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                          />
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          <button
                            type="button"
                            onClick={() => setEditMilestoneForm((f) => ({ ...f, icon: "" }))}
                            className={`rounded-lg border px-2 py-0.5 text-xs transition ${!editMilestoneForm.icon ? "border-indigo-600 bg-indigo-600 text-white" : "border-gray-300 dark:border-gray-700 hover:border-gray-400 dark:hover:border-gray-500"}`}
                          >
                            None
                          </button>
                          {MILESTONE_ICONS.map((ic) => (
                            <button
                              key={ic.key}
                              type="button"
                              title={ic.label}
                              onClick={() => setEditMilestoneForm((f) => ({ ...f, icon: ic.key }))}
                              className={`rounded-lg border px-2 py-0.5 text-sm transition ${editMilestoneForm.icon === ic.key ? "border-indigo-600 bg-indigo-600" : "border-gray-300 dark:border-gray-700 hover:border-gray-400 dark:hover:border-gray-500"}`}
                            >
                              {ic.emoji}
                            </button>
                          ))}
                        </div>
                        <div className="flex gap-2 justify-end">
                          <button type="button" onClick={() => setEditingMilestone(null)} className="rounded-lg border border-gray-300 dark:border-gray-700 px-2.5 py-1 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition">Cancel</button>
                          <button type="submit" disabled={savingMilestone} className="rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition">
                            {savingMilestone ? "Saving…" : "Save"}
                          </button>
                        </div>
                      </form>
                    ) : (
                      <div key={m.id} className="relative flex gap-3 pb-5 group">
                        {/* Timeline node */}
                        <div className={`relative z-10 mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2 bg-white dark:bg-gray-950 ${m.icon ? "border-indigo-500 dark:border-indigo-600 text-base" : "border-gray-300 dark:border-gray-700 text-xs text-gray-500"}`}>
                          {m.icon ? MILESTONE_ICON_MAP[m.icon] ?? "◆" : "◆"}
                        </div>
                        {/* Content */}
                        <div className="flex-1 min-w-0 pt-0.5">
                          <p className="font-medium text-sm leading-snug">{m.title}</p>
                          {m.description && (
                            <p className="text-xs text-gray-600 dark:text-gray-400 mt-0.5 whitespace-pre-wrap">{m.description}</p>
                          )}
                          <div className="flex items-center gap-3 mt-1">
                            {m.milestone_date && (
                              <span className="text-xs text-gray-500 dark:text-gray-600">{formatFloatingDate(m.milestone_date)}</span>
                            )}
                            {m.session_id && (() => {
                              const linkedSession = sessions.find((s) => s.id === m.session_id);
                              return linkedSession ? (
                                <Link to={`/sessions/${m.session_id}`} className="text-xs text-indigo-400 hover:text-indigo-300 transition">
                                  {linkedSession.title ?? "Untitled Session"} ↗
                                </Link>
                              ) : null;
                            })()}
                          </div>
                          {m.generated && (
                            <p className="mt-1 text-xs text-amber-500">Generated from NPC appearance history</p>
                          )}
                          {isGm && !m.generated && (
                            <div className="flex gap-3 mt-1 opacity-0 group-hover:opacity-100 transition">
                              <button
                                onClick={() => {
                                  setEditingMilestone(m.id);
                                  setEditMilestoneForm({
                                    title: m.title,
                                    description: m.description ?? "",
                                    session_id: m.session_id ?? "",
                                    milestone_date: utcIsoToDateInput(m.milestone_date),
                                    icon: m.icon ?? "",
                                  });
                                }}
                                className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                              >
                                Edit
                              </button>
                              <button onClick={() => handleDeleteMilestone(m.id)} className="text-xs text-red-400 hover:text-red-300 transition">Delete</button>
                            </div>
                          )}
                        </div>
                      </div>
                    )
                  )}
                </div>
              </div>
            )}
          </div>
          {/* ══ END RIGHT RAIL ═══════════════════════════════════════════════ */}

        </div>
      </main>

      {/* ── Merge notes modal ────────────────────────────────────────────────── */}
      {mergeSource && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4">
          <div className="w-full max-w-lg rounded-2xl bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 shadow-xl p-6 space-y-5">
            <div>
              <h2 className="text-base font-semibold mb-1">Merge notes into another session</h2>
              <p className="text-xs text-gray-500 dark:text-gray-500">
                Copy the GM public note from <span className="font-medium text-gray-700 dark:text-gray-300">{mergeSource.title || "Untitled Session"}</span> into a different session. Edit the text below before saving.
              </p>
            </div>

            {mergeLoading ? (
              <p className="text-sm text-gray-500">Loading note…</p>
            ) : (
              <form onSubmit={handleMergeNotes} className="space-y-4">
                <div>
                  <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Target session</label>
                  <select
                    value={mergeTargetId}
                    onChange={(e) => setMergeTargetId(e.target.value)}
                    required
                    className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  >
                    <option value="">— Select a session —</option>
                    {[...upcomingSessions, ...completedSessions].map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.title || "Untitled Session"} ({s.status})
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">Note content</label>
                  <textarea
                    value={mergeContent}
                    onChange={(e) => setMergeContent(e.target.value)}
                    rows={6}
                    placeholder="No GM public note on this cancelled session."
                    className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-y"
                  />
                  <p className="text-xs text-gray-500 dark:text-gray-600 mt-1">
                    This will replace the target session's GM public note. Edit freely before saving.
                  </p>
                </div>

                {mergeError && (
                  <p className="text-sm text-red-400">{mergeError}</p>
                )}

                <div className="flex justify-end gap-3">
                  <button
                    type="button"
                    onClick={() => setMergeSource(null)}
                    className="rounded-lg border border-gray-300 dark:border-gray-700 px-4 py-2 text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={mergeSaving || !mergeTargetId || !mergeContent.trim()}
                    className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                  >
                    {mergeSaving ? "Saving…" : "Save to session"}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}

      {/* ── Delete campaign modal (#405) ─────────────────────────────────────── */}
      {deleteModalOpen && campaign && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4">
          <div className="w-full max-w-lg rounded-2xl bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 shadow-xl p-6 space-y-5">
            <div>
              <h2 className="text-base font-semibold mb-1 text-red-400">
                Delete {campaign.name}
              </h2>
              <p className="text-xs text-gray-500 dark:text-gray-500">
                This removes the campaign and everything in it — every session, transcript, summary, wiki entry, note and ledger entry.
              </p>
            </div>

            {/* The grace period is the point of #405: say so plainly, so a GM
                who has just made a mistake knows there is a way back before
                they go looking for one. */}
            <p className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-xs text-gray-600 dark:text-gray-400">
              It goes to the trash first and can be restored from your dashboard for 30 days. After that it is permanently deleted.
            </p>

            {/* Offering the export here rather than only on the page behind is
                the whole "auto-offer the export before finalising" criterion —
                at the moment it is relevant, not somewhere it must be
                remembered. */}
            <div className="flex items-center justify-between gap-3 rounded-lg border border-gray-200 dark:border-gray-800 px-3 py-2">
              <span className="text-xs text-gray-500 dark:text-gray-500">
                Take a copy first?
              </span>
              <button
                type="button"
                onClick={handleExport}
                disabled={exportingCampaign}
                className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition disabled:opacity-50"
              >
                {exportingCampaign ? "Exporting…" : "Export campaign"}
              </button>
            </div>

            <div>
              <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
                Type <span className="font-semibold text-gray-700 dark:text-gray-300">{campaign.name}</span> to confirm
              </label>
              <input
                autoFocus
                type="text"
                aria-label="Type campaign name to confirm deletion"
                value={deleteConfirmText}
                onChange={(e) => setDeleteConfirmText(e.target.value)}
                className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-red-500"
              />
            </div>

            {deleteError && <p className="text-sm text-red-400">{deleteError}</p>}

            <div className="flex justify-end gap-3">
              <button
                type="button"
                onClick={() => setDeleteModalOpen(false)}
                className="rounded-lg border border-gray-300 dark:border-gray-700 px-4 py-2 text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleDelete}
                disabled={deleteBusy || deleteConfirmText.trim() !== campaign.name}
                className="rounded-lg bg-red-700 px-4 py-2 text-sm font-medium hover:bg-red-600 disabled:opacity-50 transition"
              >
                {deleteBusy ? "Deleting…" : "Delete campaign"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ── Erase member recordings modal (#118) ─────────────────────────────── */}
      {eraseTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4">
          <div className="w-full max-w-lg rounded-2xl bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 shadow-xl p-6 space-y-5">
            <div>
              <h2 className="text-base font-semibold mb-1 text-red-400">
                Erase {eraseTarget.display_name}'s recordings
              </h2>
              <p className="text-xs text-gray-500 dark:text-gray-500">
                Replaces this member's transcript lines with [removed], deletes their voice recordings and attributed quotes across this campaign. This cannot be undone.
              </p>
            </div>

            <div>
              <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
                Type <span className="font-semibold text-gray-700 dark:text-gray-300">{eraseTarget.display_name}</span> to confirm
              </label>
              <input
                autoFocus
                type="text"
                aria-label="Type member name to confirm erasure"
                value={eraseConfirmText}
                onChange={(e) => setEraseConfirmText(e.target.value)}
                className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-red-500"
              />
            </div>

            <label className="flex items-start gap-2 text-xs text-gray-500 dark:text-gray-500">
              <input
                type="checkbox"
                checked={eraseRegenerate}
                onChange={(e) => setEraseRegenerate(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                Regenerate session summaries
                <br />
                Re-runs the LLM on affected sessions and may change approved summaries.
              </span>
            </label>

            {eraseError && (
              <p className="text-sm text-red-400">{eraseError}</p>
            )}

            <div className="flex justify-end gap-3">
              <button
                type="button"
                onClick={cancelEraseMember}
                className="rounded-lg border border-gray-300 dark:border-gray-700 px-4 py-2 text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleEraseMember}
                disabled={eraseSaving || eraseConfirmText.trim() !== eraseTarget.display_name}
                className="rounded-lg bg-red-700 px-4 py-2 text-sm font-medium hover:bg-red-600 disabled:opacity-50 transition"
              >
                {eraseSaving ? "Erasing…" : "Confirm erasure"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
