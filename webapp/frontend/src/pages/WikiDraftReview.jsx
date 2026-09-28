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
import { Link, useNavigate, useParams } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";
import BlockedState from "../components/BlockedState.jsx";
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
  resetLoreDraft,
} from "../api/campaigns.js";
import { fetchGameSystemSchema } from "../api/gameSystems.js";
import {
  statFieldLabel,
  formatStatValue,
  FieldInput,
  buildValuesPayload,
} from "../components/StatBlockEditor.jsx";
import { BodyWithLinks, buildWikiEntryLookup } from "../wiki/legacyDraftBody.jsx";
import { HOME } from "../vocabulary.js";

const POLL_INTERVAL_MS = 2000;
const AUTOSAVE_DEBOUNCE_MS = 1000;

// How long this page keeps asking before it admits it does not know (#395).
// The banner promises "usually under 30 seconds", and the backend's own
// stale-draft threshold is 15 minutes, so three is long enough that a slow LLM
// call is never called stuck and short enough to be worth showing.
const POLL_TIMEOUT_MINUTES = 3;
const POLL_TIMEOUT_MS = POLL_TIMEOUT_MINUTES * 60 * 1000;

/**
 * What each draft flow is called, what its Approve button does, and the one
 * sentence that says so — in one place (#385).
 *
 * Every flow except merge and convert_stats used to read "LLM rephrase of",
 * so a generated backstory announced itself as a rephrasing; and every one of
 * them offered "Approve and replace article", including the two that replace
 * nothing. The words have to match what `approve_draft` actually does:
 *
 *   rephrase / promote      the body is rewritten and replaced
 *   merge                   the body is replaced by the LLM's merged version
 *   expand_backstory        the body comes back whole with a section added,
 *                           so replacing it is an append in effect
 *   generate_statblock      stat rows are appended; the prose is untouched
 *   convert_stats           a stat block is written; the prose is untouched
 */
const DRAFT_KINDS = {
  rephrase: {
    label: "LLM rephrase of",
    approve: "Approve and replace article",
    blurb:
      "Review the draft below. You can edit it directly, send it back to the LLM with " +
      "comments, or approve it to replace the article (the previous version is saved in " +
      "the article's edit history).",
  },
  merge: {
    label: "Merging a suggestion into",
    approve: "Approve merged article",
    blurb:
      "The LLM has merged the suggestion into the article's existing text — what you see " +
      "on the right is the whole article, not just the new part. Edit it directly, send it " +
      "back with comments, or approve it to replace the article with this merged version " +
      "(the previous version is saved in the article's edit history).",
  },
  expand_backstory: {
    label: "Generated backstory for",
    approve: "Approve and add to article",
    blurb:
      "The draft below is the article's existing text with a new backstory section added " +
      "to the end — nothing has been taken out. Edit it directly, send it back to the LLM " +
      "with comments, or approve it to add it to the article (the previous version is " +
      "saved in the article's edit history).",
  },
  generate_statblock: {
    label: "Generated stat block for",
    approve: "Approve stat block",
    blurb:
      "Review the proposed stat block below. Approving adds it to the article; the " +
      "article's text is not rewritten, though any edits you make to it here are saved " +
      "along with it.",
  },
  convert_stats: {
    label: "Stat conversion for",
    approve: "Approve stat block",
    blurb: null, // convert_stats has its own, longer explanation below.
  },
  promote: {
    label: "Cleaned-up article for",
    approve: "Approve and replace article",
    blurb:
      "The LLM has turned this entry's scratch content into a finished article. Edit it " +
      "directly, send it back with comments, or approve it to replace the article (the " +
      "previous version is saved in the article's edit history).",
  },
};

/**
 * Which set of words a draft gets. `source_proposal_id` wins over `mode`
 * because merge drafts created before #130 defaulted their mode to
 * "rephrase" — the backend's own generator makes the same fallback.
 */
function draftKind(draft) {
  if (draft?.source_proposal_id) return DRAFT_KINDS.merge;
  return DRAFT_KINDS[draft?.mode] ?? DRAFT_KINDS.rephrase;
}

// `current_sidebar_fields` is null for most drafts and a list of proposed
// stat-block rows for `generate_statblock` drafts. Normalise so every row has
// a visibility, defaulting to "gm" (hidden from players) like the backend does.
function normalizeSidebarFields(fields) {
  if (fields === null || fields === undefined) return null;
  return fields.map((f) => ({
    label: f.label ?? "",
    value: f.value ?? "",
    visibility: f.visibility ?? "gm",
  }));
}

// Schema-targeted stat drafts (generate_statblock #142 / convert_stats #145) edit
// the structured `stats` envelope, so their loose sidebar-row editor is suppressed
// — the GM edits typed fields against the schema instead (#213).
function sidebarFromDraft(d) {
  if (d?.current_stats != null) return null;
  return normalizeSidebarFields(d?.current_sidebar_fields);
}

// Local editable copy of a draft's proposed `stats` envelope, or null for drafts
// that carry no structured stats. convert_stats drafts always get an (empty)
// editable envelope so the GM can fill one in even when the LLM mapped nothing.
function statsFromDraft(d) {
  if (!d) return null;
  if (d.current_stats != null) {
    return {
      values: { ...(d.current_stats.values ?? {}) },
      visibility: d.current_stats.visibility ?? "gm",
    };
  }
  if (d.mode === "convert_stats") return { values: {}, visibility: "gm" };
  return null;
}

// Colour for a convert_stats provenance note's confidence (#145).
function confidenceClass(confidence) {
  if (confidence === "high") return "text-emerald-500";
  if (confidence === "medium") return "text-amber-500";
  if (confidence === "low") return "text-red-400";
  return "text-gray-500";
}

export default function WikiDraftReview() {
  const { id: campaignId, entryId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();

  const [campaign, setCampaign] = useState(null);
  const [schema, setSchema] = useState(null); // system stat schema, for convert_stats labels
  const [article, setArticle] = useState(null);
  const [allEntries, setAllEntries] = useState([]);
  const [members, setMembers] = useState([]);
  const [draft, setDraft] = useState(null);
  const [editedBody, setEditedBody] = useState("");
  const [editedTitle, setEditedTitle] = useState("");
  const [editedPronouns, setEditedPronouns] = useState("");
  const [editedSidebarFields, setEditedSidebarFields] = useState(null); // null | [{label,value,visibility}]
  const [editedStats, setEditedStats] = useState(null); // null | {values, visibility}
  const [comments, setComments] = useState("");
  // Which article's review the page in hand was built from. "Loading" is that
  // comparison rather than a flag the fetch effect has to raise on its way
  // past (#182).
  const [loadedFor, setLoadedFor] = useState(null);
  const [error, setError] = useState(null);
  const reviewKey = `${campaignId}|${entryId}`;
  const loading = loadedFor !== reviewKey;
  const [actionError, setActionError] = useState(null);
  const [saving, setSaving] = useState(false);
  const [saveState, setSaveState] = useState("idle"); // idle | saving | saved | dirty
  const [statsSaving, setStatsSaving] = useState(false);
  // The draft a stat autosave last landed for. Everything else the indicator
  // says is derived from the form; see `statsSaveState` below.
  const [statsSavedFor, setStatsSavedFor] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [resetting, setResetting] = useState(false); // #416 — reset a stuck `generating` draft
  const [resetError, setResetError] = useState(null);
  // #395 — the generation poll used to handle exactly one failure ("not
  // found") and swallow every other one, so a 500 or a dropped connection left
  // "Generating draft…" on screen for ever. A failed poll now says so, and
  // after POLL_TIMEOUT_MS the page stops pretending it is still watching.
  const [pollError, setPollError] = useState(null);
  const [pollStalled, setPollStalled] = useState(false);
  const [checkingAgain, setCheckingAgain] = useState(false);
  const [pollEpoch, setPollEpoch] = useState(0); // bumped to restart the watch

  const lastSyncedRef = useRef({ body: "", title: "", pronouns: "", sidebarFields: null });

  // ── Initial load ───────────────────────────────────────────────────────────
  useEffect(() => {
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
          const sidebarFields = sidebarFromDraft(d);
          setDraft(d);
          setEditedBody(d.current_body ?? "");
          setEditedTitle(d.current_title ?? "");
          setEditedPronouns(d.current_pronouns ?? "");
          setEditedSidebarFields(sidebarFields);
          setEditedStats(statsFromDraft(d));
          lastSyncedRef.current = {
            body: d.current_body ?? "",
            title: d.current_title ?? "",
            pronouns: d.current_pronouns ?? "",
            sidebarFields,
          };
        }
        setError(null);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoadedFor(reviewKey));
  }, [campaignId, entryId, reviewKey]);

  const isGm = members.some((m) => m.user_id === user?.id && m.role === "gm");

  // Schema section for this entry type (the group/field definitions), used to
  // render the typed stat form and to serialise edits back the way #140 does.
  const entryType = article?.entry?.entry_type;
  const statsSection = schema?.definition?.[entryType] ?? null;

  // The cleaned {values, visibility} the server would store for the current
  // edits, or null when this draft carries no editable stats.
  function cleanedStatsPayload() {
    if (!editedStats || !statsSection) return null;
    return {
      values: buildValuesPayload(statsSection, editedStats.values ?? {}),
      visibility: editedStats.visibility ?? "gm",
    };
  }

  // Whether the edited stats differ from what's persisted on the draft. Compared
  // against the SERVER envelope (draft.current_stats) rather than the raw form
  // state so serialisation (dropping blanks / coercing ints) round-trips cleanly
  // and does not wedge the autosave in a permanently-dirty loop.
  function isStatsDirty() {
    const cleaned = cleanedStatsPayload();
    if (!cleaned) return false;
    const server = draft?.current_stats ?? { values: {}, visibility: "gm" };
    return (
      JSON.stringify(cleaned.values) !== JSON.stringify(server.values ?? {}) ||
      cleaned.visibility !== (server.visibility ?? "gm")
    );
  }

  // #182 — the stat indicator used to be state the autosave effect pushed
  // around, including a "not dirty any more, go back to idle" write that fired
  // on the render right after a save landed and so wiped "Saved" before anyone
  // could read it. Only the two facts the *write* knows are stored now; the
  // rest is arithmetic.
  const statsDirty = isStatsDirty();
  const statsSaveState = statsSaving
    ? "saving"
    : statsDirty
      ? "dirty"
      : draft?.id != null && statsSavedFor === draft.id
        ? "saved"
        : "idle";

  // Whether local edits differ from what's persisted on the draft.
  function isDirtyAgainst(local) {
    return (
      editedBody !== local.body ||
      editedTitle !== local.title ||
      editedPronouns !== local.pronouns ||
      JSON.stringify(editedSidebarFields) !== JSON.stringify(local.sidebarFields) ||
      isStatsDirty()
    );
  }

  // Shared PATCH payload builder — includes current_sidebar_fields only for
  // free-form stat drafts, and current_stats only for schema-targeted ones.
  function buildPatchPayload() {
    const payload = {
      current_body: editedBody,
      current_title: editedTitle,
      current_pronouns: editedPronouns || null,
    };
    if (editedSidebarFields !== null) {
      payload.current_sidebar_fields = editedSidebarFields;
    }
    const cleanedStats = cleanedStatsPayload();
    if (cleanedStats) {
      payload.current_stats = cleanedStats;
    }
    return payload;
  }

  function updateSidebarField(index, patch) {
    setEditedSidebarFields((prev) => (prev ?? []).map((f, i) => (i === index ? { ...f, ...patch } : f)));
  }

  // Adopt a freshly-polled draft, resetting the editor to the new body unless
  // the GM has typed since the last sync.
  function adoptFreshDraft(fresh) {
    setDraft(fresh);
    if (fresh.status === "generating") return;
    const local = lastSyncedRef.current;
    if (
      local.body === editedBody &&
      local.title === editedTitle &&
      local.pronouns === editedPronouns &&
      JSON.stringify(local.sidebarFields) === JSON.stringify(editedSidebarFields)
    ) {
      const sidebarFields = sidebarFromDraft(fresh);
      setEditedBody(fresh.current_body ?? "");
      setEditedTitle(fresh.current_title ?? "");
      setEditedPronouns(fresh.current_pronouns ?? "");
      setEditedSidebarFields(sidebarFields);
      setEditedStats(statsFromDraft(fresh));
      lastSyncedRef.current = {
        body: fresh.current_body ?? "",
        title: fresh.current_title ?? "",
        pronouns: fresh.current_pronouns ?? "",
        sidebarFields,
      };
    }
  }

  // ── Poll while generating ──────────────────────────────────────────────────
  useEffect(() => {
    if (!draft || draft.status !== "generating") return;
    const startedAt = Date.now();
    const id = setInterval(async () => {
      // Stop asking eventually. A poll that never gives up is why a worker that
      // died mid-generation left this page saying "Generating draft…" for as
      // long as the tab stayed open (#395).
      if (Date.now() - startedAt > POLL_TIMEOUT_MS) {
        clearInterval(id);
        setPollStalled(true);
        return;
      }
      try {
        const fresh = await fetchLoreDraft(campaignId, entryId);
        setPollError(null);
        adoptFreshDraft(fresh);
      } catch (e) {
        // A 404 means the draft was discarded elsewhere — bail to the article.
        // Anything else (a 500, a dropped connection) is worth saying out loud
        // while we keep trying, rather than silently swallowing.
        if (/not found/i.test(e.message)) {
          navigate(`/campaigns/${campaignId}/wiki/${entryId}`);
          return;
        }
        setPollError(e.message);
      }
    }, POLL_INTERVAL_MS);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft?.status, campaignId, entryId, pollEpoch]);

  // "Check again" after the watch has timed out (or a poll has been failing):
  // one immediate read, then restart the interval with a fresh deadline.
  async function handleCheckAgain() {
    if (checkingAgain) return;
    setCheckingAgain(true);
    setPollError(null);
    try {
      const fresh = await fetchLoreDraft(campaignId, entryId);
      adoptFreshDraft(fresh);
      setPollStalled(false);
      setPollEpoch((n) => n + 1);
    } catch (e) {
      setPollError(e.message);
    } finally {
      setCheckingAgain(false);
    }
  }

  // ── Stat schema for the schema-targeted stat drafts (#145 / #142 / #213) ────
  // convert_stats and generate_statblock drafts render an editable, typed stat
  // form projected from the linked system's schema; fetch it so we can render the
  // right widget per field and label the keys. A missing schema just leaves the
  // form to fall back to a read-only projection — never blocks the page.
  useEffect(() => {
    if (draft?.mode !== "convert_stats" && draft?.mode !== "generate_statblock") return;
    const systemId = campaign?.game_system_ref?.id;
    if (!systemId) return;
    let cancelled = false;
    fetchGameSystemSchema(systemId)
      .then((s) => { if (!cancelled) setSchema(s); })
      .catch(() => { if (!cancelled) setSchema(null); });
    return () => { cancelled = true; };
  }, [draft?.mode, campaign?.game_system_ref?.id]);

  // ── Debounced autosave of GM inline edits ──────────────────────────────────
  useEffect(() => {
    if (!draft || draft.status !== "ready") return;
    const local = lastSyncedRef.current;
    const dirty =
      editedBody !== local.body ||
      editedTitle !== local.title ||
      editedPronouns !== local.pronouns ||
      JSON.stringify(editedSidebarFields) !== JSON.stringify(local.sidebarFields);
    if (!dirty) {
      setSaveState((s) => (s === "saving" ? s : "idle"));
      return;
    }
    setSaveState("dirty");
    const timer = setTimeout(async () => {
      try {
        setSaving(true);
        setSaveState("saving");
        const payload = {
          current_body: editedBody,
          current_title: editedTitle,
          current_pronouns: editedPronouns || null,
        };
        if (editedSidebarFields !== null) payload.current_sidebar_fields = editedSidebarFields;
        const updated = await patchLoreDraft(campaignId, entryId, draft.id, payload);
        setDraft(updated);
        lastSyncedRef.current = {
          body: updated.current_body ?? "",
          title: updated.current_title ?? "",
          pronouns: updated.current_pronouns ?? "",
          sidebarFields: sidebarFromDraft(updated),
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
  }, [editedBody, editedTitle, editedPronouns, editedSidebarFields, draft, campaignId, entryId]);

  // ── Debounced autosave of GM stat-value edits (#213) ───────────────────────
  // Schema-targeted stat drafts (generate_statblock / convert_stats) let the GM
  // correct a proposed value before approving. This mirrors the body autosave but
  // patches the structured `stats` envelope; a server 400 (edited value no longer
  // validates) surfaces inline.
  useEffect(() => {
    if (!draft || draft.status !== "ready") return;
    if (!editedStats || !statsSection) return;
    if (!statsDirty) return;
    const cleanedStats = cleanedStatsPayload();
    const timer = setTimeout(async () => {
      try {
        setStatsSaving(true);
        const updated = await patchLoreDraft(campaignId, entryId, draft.id, {
          current_stats: cleanedStats,
        });
        setDraft(updated);
        setStatsSavedFor(updated.id);
      } catch (e) {
        // The edits are still dirty, so the indicator says so on its own.
        setActionError(`Autosave failed: ${e.message}`);
      } finally {
        setStatsSaving(false);
      }
    }, AUTOSAVE_DEBOUNCE_MS);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editedStats, draft, schema, article, campaignId, entryId]);

  // ── Handlers ───────────────────────────────────────────────────────────────
  async function handleApprove() {
    if (!draft || saving || statsSaving || submitting) return;
    setSubmitting(true);
    setActionError(null);
    try {
      // Flush any pending edits first so approve picks up the latest body.
      const local = lastSyncedRef.current;
      if (isDirtyAgainst(local)) {
        await patchLoreDraft(campaignId, entryId, draft.id, buildPatchPayload());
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
      if (isDirtyAgainst(local)) {
        await patchLoreDraft(campaignId, entryId, draft.id, buildPatchPayload());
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

  // #416 — a draft can wedge in `generating` if the worker died mid-run. The
  // backend refuses to reset one still within its first 15 minutes (that's
  // just a slow LLM call), so a 409 here is expected and shown inline rather
  // than folded into the page-level actionError.
  async function handleResetDraft() {
    if (!draft || resetting) return;
    setResetting(true);
    setResetError(null);
    try {
      const updated = await resetLoreDraft(campaignId, entryId, draft.id);
      setDraft(updated);
    } catch (e) {
      setResetError(e.message);
    } finally {
      setResetting(false);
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
      <BlockedState
        message="Only the GM can review a wiki draft."
        detail="A draft is a proposed rewrite of an article; it becomes part of the wiki once the GM accepts it. The article as it stands is open to you."
        links={[
          { to: `/campaigns/${campaignId}/wiki/${entryId}`, label: "Back to the article" },
          { to: `/campaigns/${campaignId}/wiki`, label: "Back to the wiki" },
          { to: "/dashboard", label: HOME },
        ]}
      />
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

  const entryByTitle = buildWikiEntryLookup(allEntries);
  const isGenerating = draft.status === "generating";
  const isReady = draft.status === "ready";
  const isFailed = draft.status === "failed";
  const kind = draftKind(draft);
  // convert_stats (#145): the meaningful proposal is a mapped stat block, not a
  // prose rewrite — the body is seeded unchanged, so render it read-only for
  // reference and show the proposed stats with per-field provenance instead.
  const isConvertStats = draft.mode === "convert_stats";
  const statRows = Object.entries(draft.current_stats?.values ?? {});
  const notesByKey = {};
  (draft.current_stats_notes ?? []).forEach((n) => {
    if (n?.key) notesByKey[n.key] = n;
  });
  // The editable stat form shows for schema-targeted stat drafts: convert_stats
  // always (even an empty mapping is fillable), generate_statblock only when the
  // worker staged a structured envelope (#142). Free-form generate_statblock
  // (no envelope) keeps the #130 loose-row editor below.
  const showStatsForm = isReady && (isConvertStats || draft.current_stats != null);

  return (
    <PageShell>
      <header className="border-b border-gray-200 dark:border-gray-800 px-4 py-3 flex items-center gap-4">
        <Link
          to={`/campaigns/${campaignId}/wiki/${entryId}`}
          className="text-sm text-gray-500 hover:text-gray-900 dark:hover:text-white transition"
        >
          ← Back to article
        </Link>
      </header>

      <div className="px-6 py-6 max-w-7xl mx-auto">
        <div className="mb-6">
          <p className="text-xs font-semibold uppercase tracking-wide text-gray-500">
            {kind.label}
          </p>
          <h1 className="mt-1 text-2xl font-bold">{article?.entry?.title}</h1>
          <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">
            {kind.blurb ?? (
              <>
                Review the proposed stat block below, mapped from this article's existing
                text. Approving appends it to the article's stat block — the prose is left
                unchanged.
              </>
            )}
          </p>
        </div>

        <DraftStatusBanner
          status={draft.status}
          iteration={draft.iteration_count}
          error={draft.last_error}
          stalled={pollStalled}
        />

        {actionError && (
          <div className="mb-4 rounded border border-red-700 bg-red-950 px-3 py-2 text-sm text-red-200">
            {actionError}
          </div>
        )}

        {isConvertStats ? (
          /* convert_stats: prose is unchanged — show it read-only for reference. */
          <section className="space-y-3">
            <h2 className="text-sm font-semibold uppercase tracking-wide text-gray-500">
              Article text (unchanged)
            </h2>
            <div className="rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-50 dark:bg-gray-900/40 p-4 max-h-[50vh] overflow-y-auto">
              <BodyWithLinks
                body={article?.entry?.body ?? ""}
                entryByTitle={entryByTitle}
                campaignId={campaignId}
              />
            </div>
          </section>
        ) : (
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
                {pollStalled ? (
                  <>
                    <p className="font-medium">This page has stopped waiting.</p>
                    <p className="mt-1 text-amber-300/80">
                      The draft has been generating for over {POLL_TIMEOUT_MINUTES} minutes, so
                      the automatic refresh has stopped. Check again, or reset the draft and
                      start over.
                    </p>
                  </>
                ) : (
                  <>
                    <p className="font-medium">The LLM is working on this draft.</p>
                    <p className="mt-1 text-amber-300/80">
                      This page will refresh automatically when it is ready (usually under 30 seconds).
                    </p>
                  </>
                )}
                {pollError && (
                  <p className="mt-2 text-xs text-red-300">
                    Couldn&apos;t check on the draft: {pollError}
                  </p>
                )}
                <div className="mt-3 flex flex-wrap items-center gap-4">
                  <button
                    onClick={handleCheckAgain}
                    disabled={checkingAgain}
                    className="text-xs text-amber-300/70 underline hover:text-amber-200 disabled:opacity-50 transition"
                  >
                    {checkingAgain ? "Checking…" : "Check again"}
                  </button>
                  <button
                    onClick={handleResetDraft}
                    disabled={resetting}
                    className="text-xs text-amber-300/70 underline hover:text-amber-200 disabled:opacity-50 transition"
                  >
                    {resetting ? "Resetting…" : "This looks stuck — reset"}
                  </button>
                </div>
                {resetError && (
                  <p className="mt-2 text-xs text-red-300">{resetError}</p>
                )}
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
        )}

        {/* Proposed stat block — editable typed form for schema-targeted stat
            drafts (#213): convert_stats (#145) and generate_statblock (#142). */}
        {showStatsForm && (
          <section className="mt-8 rounded-lg border border-amber-700 bg-amber-950/20 p-4">
            <div className="flex items-baseline justify-between">
              <h2 className="text-sm font-semibold uppercase tracking-wide text-gray-500">
                {isConvertStats
                  ? "Proposed stat block (mapped from existing text)"
                  : "Proposed stat block"}
              </h2>
              <SaveIndicator state={statsSaveState} />
            </div>
            <p className="mt-1 text-xs text-amber-300/80">
              {isConvertStats ? (
                <>
                  These values were mapped from the article's existing text into the{" "}
                  {campaign?.game_system_ref?.short_name ?? "campaign"} schema. Correct any field
                  below before approving — each shows how confident the mapping is and where it
                  came from. Approving appends this stat block (
                  <strong>hidden from players by default</strong>); the prose is not changed.
                </>
              ) : (
                <>
                  Review and correct the generated stats below before approving. They are saved as
                  the article's structured stat block (
                  <strong>hidden from players by default</strong>).
                </>
              )}
            </p>
            {isConvertStats && statRows.length === 0 && (
              <p className="mt-3 text-xs text-gray-500">
                The LLM did not find any stats to map from this article's text — you can fill in
                the fields below or discard this draft.
              </p>
            )}
            {statsSection ? (
              <StatFieldsForm
                section={statsSection}
                values={editedStats?.values ?? {}}
                visibility={editedStats?.visibility ?? "gm"}
                notesByKey={notesByKey}
                onValueChange={(key, next) =>
                  setEditedStats((prev) => ({
                    values: { ...(prev?.values ?? {}), [key]: next },
                    visibility: prev?.visibility ?? "gm",
                  }))
                }
                onVisibilityChange={(next) =>
                  setEditedStats((prev) => ({
                    values: { ...(prev?.values ?? {}) },
                    visibility: next,
                  }))
                }
              />
            ) : (
              /* Schema not loaded yet (or none) — read-only projection fallback. */
              statRows.length > 0 && (
                <dl className="mt-3 grid gap-x-6 gap-y-2 sm:grid-cols-2">
                  {statRows.map(([key, value]) => {
                    const note = notesByKey[key];
                    return (
                      <div
                        key={key}
                        className="flex flex-col border-b border-gray-200 dark:border-gray-800 py-1.5"
                      >
                        <div className="flex justify-between gap-3">
                          <dt className="text-xs font-medium text-gray-500 dark:text-gray-400">
                            {statFieldLabel(schema, entryType, key)}
                          </dt>
                          <dd className="text-right text-sm text-gray-800 dark:text-gray-200">
                            {formatStatValue(value)}
                          </dd>
                        </div>
                        {note && (
                          <p className="mt-0.5 text-[11px] text-gray-500">
                            <span className={confidenceClass(note.confidence)}>
                              {note.confidence}
                            </span>
                            {note.source ? ` · ${note.source}` : ""}
                          </p>
                        )}
                      </div>
                    );
                  })}
                </dl>
              )
            )}
          </section>
        )}

        {/* Proposed stat block (generate_statblock drafts only) */}
        {!isConvertStats && editedSidebarFields !== null && (isReady || isFailed) && (
          <section className="mt-8 rounded-lg border border-amber-700 bg-amber-950/20 p-4">
            <div className="flex items-baseline justify-between">
              <h2 className="text-sm font-semibold uppercase tracking-wide text-gray-500">
                Proposed stat block
              </h2>
              <SaveIndicator state={saveState} />
            </div>
            <p className="mt-1 text-xs text-amber-300/80">
              These rows will be appended to the article's sidebar on approval. Generated stats
              are <strong>hidden from players by default</strong> — toggle visibility per row
              below if you want players to see them.
            </p>
            {editedSidebarFields.length === 0 ? (
              <p className="mt-3 text-xs text-gray-500">No stat block rows were generated.</p>
            ) : (
              <div className="mt-3 space-y-2">
                {editedSidebarFields.map((field, index) => (
                  <div
                    key={index}
                    className="grid gap-2 sm:grid-cols-[1fr_1fr_auto] items-center rounded-lg border border-gray-200 dark:border-gray-800 px-3 py-2"
                  >
                    <input
                      type="text"
                      value={field.label}
                      onChange={(e) => updateSidebarField(index, { label: e.target.value })}
                      disabled={isFailed}
                      placeholder="Label"
                      aria-label={`Stat block row ${index + 1} label`}
                      className="rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-2 py-1.5 text-sm disabled:opacity-50"
                    />
                    <input
                      type="text"
                      value={field.value}
                      onChange={(e) => updateSidebarField(index, { value: e.target.value })}
                      disabled={isFailed}
                      placeholder="Value"
                      aria-label={`Stat block row ${index + 1} value`}
                      className="rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-2 py-1.5 text-sm disabled:opacity-50"
                    />
                    <select
                      value={field.visibility ?? "gm"}
                      onChange={(e) => updateSidebarField(index, { visibility: e.target.value })}
                      disabled={isFailed}
                      aria-label={`Stat block row ${index + 1} visibility`}
                      className="rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-2 py-1.5 text-sm disabled:opacity-50"
                    >
                      <option value="public">Public</option>
                      <option value="gm">GM only</option>
                      <option value="player_private">Player private</option>
                    </select>
                  </div>
                ))}
              </div>
            )}
          </section>
        )}

        {/* Iteration form */}
        {isReady && (
          <section className="mt-8 rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 p-4">
            <h2 className="text-sm font-semibold uppercase tracking-wide text-gray-500 mb-2">
              Send back to the LLM
            </h2>
            <p className="text-xs text-gray-500 mb-3">
              {isConvertStats ? (
                <>
                  Optional. Describe what the mapping got wrong (e.g. which field is off or
                  where a stat really came from), then press <strong>Send to LLM</strong> to
                  re-run the conversion.
                </>
              ) : (
                <>
                  Optional. Describe what you want changed, then press <strong>Send to LLM</strong>.
                  Your inline edits above are saved and forwarded as the working draft.
                </>
              )}
            </p>
            <textarea
              value={comments}
              onChange={(e) => setComments(e.target.value)}
              placeholder={
                isConvertStats
                  ? "e.g. AC should map from the 'Defenses' line, not the flavour text; treat 'hulking' as Large size."
                  : "e.g. Tighten the second paragraph, expand the temple section, replace the phrase 'really really' with something better."
              }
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
              disabled={!isReady || submitting || saving || statsSaving}
              className="rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 disabled:cursor-not-allowed px-4 py-2 text-sm font-medium text-white transition"
            >
              {submitting ? "Approving…" : kind.approve}
            </button>
          </div>
        </div>
      </div>
    </PageShell>
  );
}

function PageShell({ children }) {
  return <div className="bg-white dark:bg-gray-950 text-gray-900 dark:text-gray-100">{children}</div>;
}

// Editable, schema-typed stat form for a draft's proposed `stats` envelope (#213).
// Reuses #140's `FieldInput` so each field renders the correct widget for its type
// and keeps the convert_stats "confidence · source" annotation beside each field.
function StatFieldsForm({
  section,
  values,
  visibility,
  notesByKey,
  onValueChange,
  onVisibilityChange,
}) {
  const groups = section?.groups ?? [];
  return (
    <div className="mt-3 space-y-3">
      {groups.map((group) => (
        <fieldset key={group.key} className="space-y-2">
          <legend className="text-xs font-semibold uppercase tracking-wide text-gray-500">
            {group.label}
          </legend>
          <div className="grid gap-3 sm:grid-cols-[10rem_1fr] items-start">
            {(group.fields ?? []).map((field) => {
              const note = notesByKey[field.key];
              return (
                <div key={field.key} className="contents">
                  <label className="text-sm text-gray-600 dark:text-gray-300 pt-1.5">
                    {field.label}
                  </label>
                  <div className="space-y-1">
                    <FieldInput
                      field={field}
                      value={values[field.key]}
                      onChange={(next) => onValueChange(field.key, next)}
                    />
                    {note && (
                      <p className="text-[11px] text-gray-500">
                        <span className={confidenceClass(note.confidence)}>{note.confidence}</span>
                        {note.source ? ` · ${note.source}` : ""}
                      </p>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </fieldset>
      ))}
      <div className="grid gap-3 sm:grid-cols-[10rem_1fr] items-center border-t border-gray-200 dark:border-gray-800 pt-3">
        <label className="text-sm text-gray-600 dark:text-gray-300">Visibility</label>
        <select
          value={visibility}
          onChange={(e) => onVisibilityChange(e.target.value)}
          aria-label="Stat block visibility"
          className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 px-2 py-1.5 text-sm sm:w-48"
        >
          <option value="gm">GM only</option>
          <option value="public">Public</option>
          <option value="player_private">Player private</option>
        </select>
      </div>
    </div>
  );
}

function DraftStatusBanner({ status, iteration, error, stalled }) {
  if (status === "generating") {
    // Once the watch has given up, "Generating draft…" is no longer something
    // this page knows to be true — it is just the last thing it heard (#395).
    if (stalled) {
      return (
        <div className="mb-6 rounded-lg border border-red-700 bg-red-950 px-4 py-3 text-sm text-red-200">
          <span className="font-medium">Still marked as generating.</span>{" "}
          The draft has not come back, and this page is no longer refreshing itself.
        </div>
      );
    }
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
    // The convert-stats tool reports a well-formed but empty mapping (an entry
    // whose text has no stats to pull from) as a failure — but that is an
    // expected outcome, not an LLM error, so surface it gently and steer the GM
    // to the right tool. The message is unique to convert_lore_entry_stats on
    // the backend; matching it keeps this frontend-only (no schema change).
    const nothingToConvert =
      typeof error === "string" && error.includes("did not contain any stats");
    if (nothingToConvert) {
      return (
        <div className="mb-6 rounded-lg border border-amber-700 bg-amber-950/60 px-4 py-3 text-sm text-amber-200">
          <p className="font-medium">Nothing to convert.</p>
          <p className="mt-1">
            This entry's text doesn't contain any stats that map to this game system's
            schema — the AI ran fine, there just wasn't anything to convert.
          </p>
          <p className="mt-2">
            To give this entry a stat block, <strong>generate one from scratch</strong>{" "}
            instead of converting, or add stat details to the entry's text first and
            convert again. You can discard this draft below.
          </p>
        </div>
      );
    }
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
