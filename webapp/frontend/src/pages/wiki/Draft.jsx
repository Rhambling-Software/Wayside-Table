/**
 * Draft — a draft, next to the page it would change (WIKI-9, lane 8 PR P4,
 * #734, 6c:590-700). `/campaigns/:id/wiki/:entryId/draft`, and a player's
 * suggestion at `…/draft?suggestion=<draftId>` (IS-054).
 *
 * Replaces `WikiDraftReview.jsx`. Everything the LLM writes for the wiki
 * arrives here: a rephrasing, an update from a session, a backstory, a stat
 * block, converted stats (D5), a card promoted from the shelf, and a merge of
 * two pages from Wiki health (IS-060). So does a player's suggested edit,
 * where players suggest (Settings → Wiki, D233).
 *
 * **Who sees what.** Drafts are a GM's, and every read and write here is a
 * GM-only route on the server; a player is told so and nothing is fetched.
 *   - "The page now" is `GET /lore/:id` for the GM: the GM's own view, GM
 *     blocks and all, rendered through `WikiText` (which never filters).
 *   - The draft is **the table's view** — the server seeds it without a
 *     single block and merges them back on approve (`draft_service`), so the
 *     text on the right never holds a GM block to leak.
 *   - A suggestion is compared against **the page as its player reads it**
 *     (`GET /lore/:id?as_user=`, "See it as"), never against the GM's text:
 *     both sides are then text she could already read, and a GM block does
 *     not show up as something she deleted. Accepting it merges it in as hers
 *     on the server (`_accept_suggestion`), so nothing she cannot see moves.
 *
 * **Four stages** (IS-002), said the same way here and in the queue: being
 * written, failed, ready — and "stopped waiting" when the page has watched
 * for three minutes without news (#395). A draft stuck longer than the
 * server's fifteen minutes can be started over (#416), and before then the
 * reason it can't is said beside the button (WK-163).
 *
 * The draft saves itself (a second after typing stops) to the server — it is
 * the draft's own copy, not the page's — and Approve and Send it back flush
 * any edit still waiting first, so neither acts on an older text.
 */

import { useEffect, useId, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import AiNeeds from "../../components/AiNeeds.jsx";
import { useCampaignAi } from "../../hooks/useCampaignAi.js";
import {
  AudiencePill,
  Banner,
  Busy,
  Button,
  Doc,
  Field,
  Icon,
  InlineError,
  Modal,
  Section,
  Select,
  Stop,
  Textarea,
  useLeaveGuard,
} from "../../ui/index.js";
import { listWords } from "../../ui/AudiencePicker/audience.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import {
  approveLoreDraft,
  discardLoreDraft,
  fetchCampaign,
  fetchLoreDraft,
  fetchLoreEntries,
  fetchLoreEntry,
  fetchLoreSuggestions,
  fetchMembers,
  iterateLoreDraft,
  patchLoreDraft,
  resetLoreDraft,
  startLoreDraft,
} from "../../api/campaigns.js";
import { fetchSessions } from "../../api/sessions.js";
import { fetchGameSystemSchema } from "../../api/gameSystems.js";
import { buildValuesPayload, formatStatValue, statFieldLabel } from "../../wiki/statSchema.js";
import { WikiText } from "../../wiki/WikiText.jsx";
import { displayTitle } from "../../wiki/PreviewCard.jsx";
import { HAS_PRONOUNS } from "../../wiki/editorText.js";
import { changed, lineDiff, withContext } from "../../wiki/lineDiff.js";
import { WIKI } from "../../vocabulary.js";
import { draftKind, draftWords, nothingToConvert, sureWord } from "./draftWords.js";
import PronounField from "../../components/PronounField.jsx";
import "./Draft.css";

// The draft is the table's view: the server leaves GM-only blocks out of it
// and puts each back where it was on approve (#1195). Said beside the draft
// when the page has any, so the GM doesn't take them for dropped.
export const GM_TEXT_KEPT = "Your GM-only text isn’t shown here. It stays on the page when you approve.";
const GM_BLOCK = /^(?:[ \t]*>)*[ \t]*:::[ \t]*gm\b/im;
export function hasGmText(text) {
  return GM_BLOCK.test(text ?? "");
}

const POLL_INTERVAL_MS = 2000;
const AUTOSAVE_DEBOUNCE_MS = 1000;
/** How long before a save that got no answer is tried again. */
const AUTOSAVE_RETRY_MS = 5000;
/** How long the page watches before it says it has stopped (#395). */
export const POLL_TIMEOUT_MS = 3 * 60 * 1000;
/** The server's own threshold before a draft may be started over (#416). */
const STALE_AFTER_MS = 15 * 60 * 1000;

/* ── The draft's editable copy ───────────────────────────────────────────── */

// A generate_statblock draft with no schema-shaped envelope carries loose
// rows; normalise so each has a visibility, "gm" by default as the server's.
function rowsFrom(d) {
  if (d?.current_stats != null) return null;
  const rows = d?.current_sidebar_fields;
  if (rows == null) return null;
  if (d.mode === "suggestion") return rows.map((f) => ({ ...suggestedFrom(f), label: f.label ?? "", value: f.value ?? "" }));
  return rows.map((f) => ({ label: f.label ?? "", value: f.value ?? "", visibility: f.visibility ?? "gm" }));
}

// A suggested fact or timeline row keeps the audience its player chose until
// the GM chooses another (`_reviewed_items` on the server). An audience the
// 3 words below can't say reads as "theirs".
const THEIRS = "theirs";
const AUDIENCE_WORDS = { table: "public", gm: "gm" };
const wordOf = (audience) => AUDIENCE_WORDS[audience.kind] ?? THEIRS;

function suggestedFrom(item) {
  const audience = item.audience ?? item.suggested_audience ?? null;
  return {
    id: item.id,
    audience,
    visibility: item.audience ? wordOf(item.audience) : (item.visibility ?? "public"),
  };
}

function suggestedPatch({ audience, visibility, ...row }) {
  return audience && visibility === wordOf(audience) ? { ...row, audience } : { ...row, visibility };
}

/** A staged value as a line: a sheet's rows (strikes, abilities) read by their text. */
function statText(value) {
  if (Array.isArray(value) && value.some((v) => v && typeof v === "object")) {
    return value
      .map((row) =>
        row && typeof row === "object"
          ? Object.values(row)
              .filter((x) => x !== null && x !== undefined && x !== "" && typeof x !== "object")
              .join(" ")
          : String(row)
      )
      .join("; ");
  }
  return formatStatValue(value);
}

function statsFrom(d) {
  if (!d) return null;
  if (d.current_stats != null) {
    return { values: { ...(d.current_stats.values ?? {}) }, visibility: d.current_stats.visibility ?? "gm" };
  }
  if (d.mode === "convert_stats") return { values: {}, visibility: "gm" };
  return null;
}

function formFrom(d) {
  return {
    title: d?.current_title ?? "",
    pronouns: d?.current_pronouns ?? "",
    body: d?.current_body ?? "",
    rows: rowsFrom(d),
    events:
      d?.mode === "suggestion" && d.current_timeline_events
        ? d.current_timeline_events.map((e) => ({ ...suggestedFrom(e), title: e.title ?? "", details: e.details ?? "" }))
        : null,
  };
}

const sameForm = (a, b) =>
  a.title === b.title &&
  a.pronouns === b.pronouns &&
  a.body === b.body &&
  JSON.stringify(a.rows) === JSON.stringify(b.rows) &&
  JSON.stringify(a.events) === JSON.stringify(b.events);

/* ── Who sees a stat row (the server's three old words) ──────────────────── */

// Staged stat rows are clamped by the server to `public`, `gm` and
// `player_private` (`_staged_sidebar_rows`) — a narrower set than the
// audience picker offers — so they are chosen from exactly those three,
// and read back as the picker's pill.
const ROW_SEES = [
  ["gm", "GMs only"],
  ["public", "Everyone at the table"],
  ["player_private", "Its player"],
];
const pillOf = (visibility) =>
  visibility === "public"
    ? { kind: "table", people: [] }
    : visibility === "player_private"
      ? { kind: "chosen", people: [{ name: "its player" }] }
      : { kind: "gm", people: [] };

function SeesSelect({ label, value, onChange, disabled, theirs = null }) {
  return (
    <Select label={label} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
      {theirs && <option value={THEIRS}>{theirs}</option>}
      {ROW_SEES.map(([v, l]) => (
        <option key={v} value={v}>
          {l}
        </option>
      ))}
    </Select>
  );
}

/* ── One typed stat field (#213), in the kit's controls ──────────────────── */

function StatInput({ field, value, onChange, note }) {
  const checkId = useId();
  const hint = note ? `${sureWord(note.confidence)}${note.source ? ` · ${note.source}` : ""}` : undefined;
  if (field.type === "bool") {
    return (
      <label className="draft-stat draft-stat--check" htmlFor={checkId}>
        <input id={checkId} type="checkbox" checked={Boolean(value)} onChange={(e) => onChange(e.target.checked)} />{" "}
        {field.label}
        {hint && <span className="faint draft-stat__note">{hint}</span>}
      </label>
    );
  }
  if (field.type === "enum") {
    return (
      <Select label={field.label} hint={hint} value={value ?? ""} onChange={(e) => onChange(e.target.value)}>
        <option value="">—</option>
        {(field.choices ?? []).map((c) => (
          <option key={c} value={c}>
            {c}
          </option>
        ))}
      </Select>
    );
  }
  if (field.type === "list[str]" || field.type === "list[text]" || field.type === "text") {
    const list = field.type !== "text";
    return (
      <Textarea
        label={list ? `${field.label} (1 per line)` : field.label}
        hint={hint}
        rows={list ? 3 : 2}
        value={list ? (Array.isArray(value) ? value.join("\n") : "") : (value ?? "")}
        onChange={(e) => onChange(list ? e.target.value.split("\n") : e.target.value)}
      />
    );
  }
  return (
    <Field
      label={field.label}
      hint={hint}
      type={field.type === "int" ? "number" : "text"}
      value={value ?? ""}
      onChange={(e) =>
        onChange(field.type === "int" ? (e.target.value === "" ? "" : Number(e.target.value)) : e.target.value)
      }
    />
  );
}

/* ── The status line (IS-002's four stages) ──────────────────────────────── */

function DraftStatus({ draft, kind, stalled, pollError, tooSoon, busy, onCheck, onReset, onRetry, onThrow, onWrite, approveFailed, pageMoved, onApprove }) {
  const round = (draft.iteration_count ?? 0) + 1;
  if (pageMoved) {
    return (
      <Banner kind="warn" title="Wayside Table didn’t change the page">
        {pageMoved}
      </Banner>
    );
  }
  if (approveFailed) {
    return (
      <Banner kind="warn" title="Wayside Table didn’t change the page" actions={<Button size="sm" onClick={onApprove} busy={busy === "approve"}>Try again</Button>}>
        <span>{typeof approveFailed === "string" ? approveFailed : "Approving didn’t go through."}</span> The draft is still here, as it was.
      </Banner>
    );
  }
  if (draft.status === "generating") {
    if (stalled) {
      return (
        <>
          <Banner
            kind="warn"
            title="This page has stopped waiting"
            actions={
              <>
                <Button size="sm" onClick={onCheck} busy={busy === "check"}>
                  Check again
                </Button>
                <Button size="sm" variant="ghost" onClick={onReset} busy={busy === "reset"}>
                  It looks stuck: start over
                </Button>
              </>
            }
          >
            The draft hasn’t moved for 3 minutes. It may still arrive.
          </Banner>
          {tooSoon && <InlineError>{tooSoon}</InlineError>}
        </>
      );
    }
    return (
      <>
        <p className="save" role="status" aria-live="polite">
          <span className="spin" aria-hidden="true" /> Writing the draft · round {round}. It usually takes 1 or 2 minutes.
        </p>
        {pollError && <InlineError>The last check didn’t get through. Still trying.</InlineError>}
      </>
    );
  }
  if (draft.status === "failed") {
    if (kind === "convert_stats" && nothingToConvert(draft)) {
      return (
        <Banner
          kind="quiet"
          title="There were no stats in the text to convert"
          actions={
            <Button size="sm" variant="primary" onClick={onWrite} busy={busy === "write"}>
              Write a stat block
            </Button>
          }
        >
          The page never gives the numbers. Write a stat block from scratch instead.
        </Banner>
      );
    }
    return (
      <Banner
        kind="warn"
        title="The draft didn’t finish"
        actions={
          <>
            <Button size="sm" onClick={onRetry} busy={busy === "retry"}>
              Try again
            </Button>
            <Button size="sm" variant="ghost" onClick={onThrow}>
              Throw it away
            </Button>
          </>
        }
      >
        The LLM stopped before it was done. The page is as it was.
      </Banner>
    );
  }
  if (kind === "suggestion") return null;
  if (draft.last_error) {
    return (
      <Banner kind="warn" title="The last rewrite didn’t finish">
        This is the draft from before it. Send it back again, or approve it as it is.
      </Banner>
    );
  }
  return (
    <Banner kind="quiet" title={round > 1 ? `Ready · round ${round}` : "Ready"}>
      {round > 1
        ? `After ${round - 1} round${round > 2 ? "s" : ""} of your comments.`
        : "Read it, change what you like, then approve it."}
    </Banner>
  );
}

/* ── The save line (the draft's own copy) ────────────────────────────────── */

function SaveLine({ state, at, onRetry }) {
  if (state === "saving" || state === "dirty") {
    return (
      <p className="save" role="status" aria-live="polite">
        <span className="spin" aria-hidden="true" /> Saving…
      </p>
    );
  }
  if (state === "failed") {
    return (
      <p className="form__err draft-saveline" role="alert">
        <Icon name="warning" />
        <span>
          Not saved. Your changes are still here.{" "}
          <button type="button" className="linkish" onClick={onRetry}>
            Try again
          </button>
        </span>
      </p>
    );
  }
  return (
    <p className="save" role="status" aria-live="polite">
      <Icon name="good" />{" "}
      {at ? `Saved at ${at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZoneName: "short" })}` : "Saved"}
    </p>
  );
}

/* ── What a suggestion changes ───────────────────────────────────────────── */

/** What else is suggested besides the text: `[ "name", "facts", … ]`, against
 * the page as its player reads it. A list of facts or events is only staged
 * when they changed it. */
function besidesText(form, theirs, entryType) {
  return [
    theirs && form.title.trim() !== (theirs.title ?? "").trim() && "name",
    theirs && HAS_PRONOUNS.has(entryType) && (form.pronouns ?? "").trim() !== (theirs.pronouns ?? "").trim() && "pronouns",
    form.rows !== null && "facts",
    form.events !== null && "timeline",
  ].filter(Boolean);
}

/** The text line by line, then what changes besides it, so nothing is
 * accepted that this section never mentioned (#1717). */
function WhatChanged({ before, after, who, besides }) {
  const diff = useMemo(() => (before == null ? null : lineDiff(before, after)), [before, after]);
  const one = besides.length === 1 && !["facts", "pronouns"].includes(besides[0]);
  const others = besides.length ? `The ${listWords(besides)} ${one ? "changes" : "change"}` : null;
  if (diff && !diff.tooBig && !changed(diff)) {
    return (
      <p className="muted">
        The text is as {who} reads it now. {others ? `${others}; read ${one ? "it" : "them"} below.` : "Nothing else changes."}
      </p>
    );
  }
  return (
    <>
      {diff && <SuggestionDiff diff={diff} />}
      {others && <p className="muted">{others}{diff && " too"}; read {one ? "it" : "them"} below.</p>}
    </>
  );
}

function SuggestionDiff({ diff }) {
  if (diff.tooBig) return <p className="muted">Too much changed to show line by line; read the 2 texts below.</p>;
  const rows = withContext(diff, 1);
  return (
    <ol className="draft-diff" aria-label="What changed, line by line">
      {rows.map((d, i) =>
        d.kind === "gap" ? (
          <li key={i} className="draft-diff__gap">
            {d.count} unchanged {d.count === 1 ? "line" : "lines"}
          </li>
        ) : (
          <li key={i} className={`draft-diff__${d.kind}`}>
            <span className="sr-only">{d.kind === "add" ? "Added: " : d.kind === "del" ? "Taken out: " : "Unchanged: "}</span>
            <span aria-hidden="true" className="draft-diff__mark">
              {d.kind === "add" ? "+" : d.kind === "del" ? "−" : " "}
            </span>
            {d.text || " "}
          </li>
        ),
      )}
    </ol>
  );
}

/* ── The page ────────────────────────────────────────────────────────────── */

export default function Draft() {
  const { id: campaignId, entryId } = useParams();
  const [search] = useSearchParams();
  const suggestionId = search.get("suggestion");
  const navigate = useNavigate();
  const { gm, known, failed: roleFailed, retry: retryRole } = useIsGm(campaignId);
  const pagePath = `/campaigns/${campaignId}/wiki/${entryId}`;

  const loadKey = `${campaignId}|${entryId}|${suggestionId ?? ""}`;
  const [loaded, setLoaded] = useState({ key: null });
  const [attempt, setAttempt] = useState(0);

  const [draft, setDraft] = useState(null);
  const [form, setForm] = useState(formFrom(null));
  const [synced, setSynced] = useState(formFrom(null));
  const [stats, setStats] = useState(null); // {values, visibility} | null
  const [schema, setSchema] = useState({ key: null, value: null, failed: false });
  const [comments, setComments] = useState("");
  const ai = useCampaignAi(campaignId);

  const [saving, setSaving] = useState(false);
  const [saveFailed, setSaveFailed] = useState(false);
  const [savedAt, setSavedAt] = useState(null);
  const [saveNonce, setSaveNonce] = useState(0);

  const [busy, setBusy] = useState(null); // approve | send | throw | reset | check | retry | write
  const [actionError, setActionError] = useState(null);
  const [approveFailed, setApproveFailed] = useState(false); // true, or the server's reason
  const [pageMoved, setPageMoved] = useState(null); // the server's words, once the page beside the draft is reread
  const [throwOpen, setThrowOpen] = useState(false);
  const [tooSoon, setTooSoon] = useState(null);
  const [pollError, setPollError] = useState(false);
  const [stalled, setStalled] = useState(false);
  const [pollEpoch, setPollEpoch] = useState(0);

  /* ── Load (a GM's only) ─────────────────────────────────────────────────── */

  useEffect(() => {
    if (!known || !gm) return undefined;
    let live = true;
    const key = loadKey;
    const draftRead = suggestionId
      ? fetchLoreSuggestions(campaignId).then((list) => (list ?? []).find((s) => s.id === suggestionId) ?? null)
      : fetchLoreDraft(campaignId, entryId, { cache: false }).catch((e) => {
          if (e?.status === 404) return null;
          throw e;
        });
    Promise.all([
      fetchCampaign(campaignId),
      fetchLoreEntry(campaignId, entryId, { fresh: true }),
      fetchLoreEntries(campaignId).catch(() => []),
      fetchMembers(campaignId).catch(() => []),
      fetchSessions(campaignId).catch(() => []),
      draftRead,
    ])
      .then(async ([campaign, read, entries, members, sessions, d]) => {
        // A suggestion is read beside the page as its player reads it. A 403
        // (the page is no longer shared with her) leaves only her text; any
        // other failure says nothing about that, so the page didn't open.
        let her = null;
        if (d?.suggested_by?.user_id) {
          her = await fetchLoreEntry(campaignId, entryId, { asUser: d.suggested_by.user_id, fresh: true }).catch((e) => {
            if (e?.status === 403 || e?.status === 404) return null;
            throw e;
          });
        }
        if (!live) return;
        setLoaded({ key, status: "done", campaign, read, entries, members, sessions, her });
        setDraft(d);
        setForm(formFrom(d));
        setSynced(formFrom(d));
        setStats(statsFrom(d));
        setSavedAt(null);
        setSaveFailed(false);
        setApproveFailed(false);
        setPageMoved(null);
        setActionError(null);
        setTooSoon(null);
        setPollError(false);
        // A draft that was already past the server's own stale mark when the
        // page opened is not one to watch for three more minutes (#416).
        setStalled(Boolean(d && d.status === "generating" && Date.now() - Date.parse(d.updated_at) > STALE_AFTER_MS));
      })
      .catch((error) => {
        if (live) setLoaded({ key, status: "failed", error });
      });
    return () => {
      live = false;
    };
  }, [campaignId, entryId, suggestionId, known, gm, loadKey, attempt]);

  const ready = loaded.key === loadKey && loaded.status === "done";
  const entry = ready ? loaded.read?.entry : null;
  const entryType = entry?.entry_type;
  const systemId = ready ? loaded.campaign?.game_system_ref?.id : null;
  const kind = draftKind(draft);
  const statDraft = kind === "convert_stats" || kind === "generate_statblock";

  /* ── The stat schema, for the stat drafts (#145, #142, #213) ────────────── */

  useEffect(() => {
    if (!statDraft || !systemId) return undefined;
    let live = true;
    fetchGameSystemSchema(systemId)
      .then((s) => live && setSchema({ key: systemId, value: s, failed: false }))
      .catch(() => live && setSchema({ key: systemId, value: null, failed: true }));
    return () => {
      live = false;
    };
  }, [statDraft, systemId]);

  const schemaNow = schema.key === systemId ? schema : { value: null, failed: false };
  // Lane 11 PR 7: a draft staged for the page's sheet names its own fields
  // (`labels`), which the old schema's form can't edit; it is shown as a list
  // and approved as it is (PR 14 draws its review).
  const sheetDraft = draft?.current_stats?.kind === "sheet_draft";
  const section = sheetDraft ? null : (schemaNow.value?.definition?.[entryType] ?? null);

  const cleanedStats = () =>
    stats && section ? { values: buildValuesPayload(section, stats.values ?? {}), visibility: stats.visibility ?? "gm" } : null;
  const statsDirty = (() => {
    const c = cleanedStats();
    if (!c) return false;
    const server = draft?.current_stats ?? { values: {}, visibility: "gm" };
    return JSON.stringify(c.values) !== JSON.stringify(server.values ?? {}) || c.visibility !== (server.visibility ?? "gm");
  })();
  const formDirty = !sameForm(form, synced);
  const dirty = formDirty || statsDirty;

  const patchBody = () => {
    const body = { current_title: form.title, current_pronouns: form.pronouns || null, current_body: form.body };
    if (form.rows !== null) {
      body.current_sidebar_fields = draft.mode === "suggestion" ? form.rows.map(suggestedPatch) : form.rows;
    }
    if (form.events !== null) {
      body.current_timeline_events = form.events.map((e) => suggestedPatch({ id: e.id, audience: e.audience, visibility: e.visibility }));
    }
    const c = cleanedStats();
    if (c) body.current_stats = c;
    return body;
  };

  /* ── Autosave ───────────────────────────────────────────────────────────── */

  useEffect(() => {
    if (!draft || draft.status !== "ready" || !dirty || busy) return undefined;
    const timer = setTimeout(async () => {
      const sent = form;
      setSaving(true);
      try {
        const updated = await patchLoreDraft(campaignId, entryId, draft.id, patchBody());
        setDraft((prev) => ({ ...prev, ...updated }));
        setSynced(sent);
        setSaveFailed(false);
        setSavedAt(new Date());
      } catch (e) {
        setSaveFailed(true);
        // No answer is worth asking again by itself; a refusal would only be repeated.
        if (!e?.status || e.status >= 500) setSaveNonce((n) => n + 1);
      } finally {
        setSaving(false);
      }
    }, saveFailed ? AUTOSAVE_RETRY_MS : AUTOSAVE_DEBOUNCE_MS);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [form, stats, draft?.id, draft?.status, dirty, busy, saveNonce, campaignId, entryId]);

  const flush = async () => {
    if (!dirty) return;
    const sent = form;
    const updated = await patchLoreDraft(campaignId, entryId, draft.id, patchBody());
    setDraft((prev) => ({ ...prev, ...updated }));
    setSynced(sent);
  };

  // Approved or thrown away, there is nothing left to lose: the move happens
  // in an effect, once the guard has stood down.
  const [gone, setGone] = useState(null); // {to, options}
  useLeaveGuard(dirty && draft?.status === "ready" && !gone, "the draft");
  useEffect(() => {
    if (gone) navigate(gone.to, gone.options);
  }, [gone, navigate]);

  /* ── Watching a draft being written ─────────────────────────────────────── */

  const adopt = (fresh) => {
    setDraft(fresh);
    if (fresh.status === "generating") return;
    if (!formDirty) {
      setForm(formFrom(fresh));
      setSynced(formFrom(fresh));
      setStats(statsFrom(fresh));
    }
  };

  useEffect(() => {
    if (!draft || draft.status !== "generating" || stalled || suggestionId) return undefined;
    const startedAt = Date.now();
    const id = setInterval(async () => {
      if (Date.now() - startedAt > POLL_TIMEOUT_MS) {
        clearInterval(id);
        setStalled(true);
        return;
      }
      try {
        const fresh = await fetchLoreDraft(campaignId, entryId, { cache: false });
        setPollError(false);
        adopt(fresh);
      } catch (e) {
        // Thrown away elsewhere: back to the page.
        if (e?.status === 404) {
          navigate(pagePath);
          return;
        }
        setPollError(true);
      }
    }, POLL_INTERVAL_MS);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft?.status, stalled, campaignId, entryId, pollEpoch]);

  /* ── Actions ────────────────────────────────────────────────────────────── */

  const act = async (name, fn) => {
    if (busy) return;
    setBusy(name);
    setActionError(null);
    try {
      await fn();
    } finally {
      setBusy(null);
    }
  };

  // Accepting was refused: when that is because the page has changed since it
  // was read here, show it as it is now, so what is accepted next is on screen.
  const rereadPage = async () => {
    const her = loaded.her && draft.suggested_by?.user_id;
    const [read, hers] = await Promise.all([
      fetchLoreEntry(campaignId, entryId, { fresh: true }),
      her ? fetchLoreEntry(campaignId, entryId, { asUser: her, fresh: true }).catch(() => null) : null,
    ]);
    if (read.entry.version_id === entry.version_id) return false;
    setLoaded((prev) => ({ ...prev, read, her: hers }));
    setDraft((prev) => ({ ...prev, page_changed_since: true }));
    return true;
  };

  const approve = () =>
    act("approve", async () => {
      setApproveFailed(false);
      setPageMoved(null);
      try {
        await flush();
        const saved = await approveLoreDraft(campaignId, entryId, draft.id, { ifVersionId: entry.version_id });
        const statsLeftOut = saved?.stats_left_out ?? [];
        // The page says which of the stat block's values it didn't take (#1710).
        setGone({ to: pagePath, options: statsLeftOut.length ? { state: { statsLeftOut } } : undefined });
      } catch (e) {
        if (e?.status === 409 && (await rereadPage().catch(() => false))) {
          setPageMoved(e.message);
          return;
        }
        setApproveFailed(e?.status && e.status < 500 ? e.message : true);
      }
    });

  const sendBack = () =>
    act("send", async () => {
      try {
        await flush();
        const updated = await iterateLoreDraft(campaignId, entryId, draft.id, comments.trim());
        setDraft(updated);
        setComments("");
        setStalled(false);
        setPollEpoch((n) => n + 1);
      } catch (e) {
        setActionError(`Wayside Table couldn’t send it back. ${e?.status && e.status < 500 ? e.message : "Try again."}`);
      }
    });

  // "Try again" on a draft that did not finish: the same request once more,
  // with the last instruction the GM gave (the server needs one to send).
  const retry = () =>
    act("retry", async () => {
      try {
        const updated = await iterateLoreDraft(campaignId, entryId, draft.id, draft.last_directive || "Try again.");
        setDraft(updated);
        setStalled(false);
        setPollEpoch((n) => n + 1);
      } catch (e) {
        setActionError(`It didn’t start again. ${e?.status && e.status < 500 ? e.message : "Try again."}`);
      }
    });

  const checkAgain = () =>
    act("check", async () => {
      setPollError(false);
      try {
        const fresh = await fetchLoreDraft(campaignId, entryId, { cache: false });
        adopt(fresh);
        setStalled(false);
        setPollEpoch((n) => n + 1);
      } catch (e) {
        if (e?.status === 404) navigate(pagePath);
        else setPollError(true);
      }
    });

  const reset = () =>
    act("reset", async () => {
      setTooSoon(null);
      try {
        const updated = await resetLoreDraft(campaignId, entryId, draft.id);
        adopt(updated);
        setStalled(false);
      } catch (e) {
        if (e?.status === 409) {
          // A 409 is also the answer when it finished meanwhile: then show it.
          const now = await fetchLoreDraft(campaignId, entryId, { cache: false }).catch(() => null);
          if (now && now.status !== "generating") {
            adopt(now);
            setStalled(false);
            return;
          }
          const minutes = Math.max(0, Math.floor((Date.now() - Date.parse(draft.updated_at)) / 60000));
          setTooSoon(
            `Not stuck yet: it started ${minutes} minute${minutes === 1 ? "" : "s"} ago, and a draft gets 15 before it can be started over.`,
          );
        } else {
          setTooSoon("Wayside Table couldn’t start it over. Try again.");
        }
      }
    });

  const throwAway = () =>
    act("throw", async () => {
      try {
        await discardLoreDraft(campaignId, entryId, draft.id);
        setThrowOpen(false);
        setGone({ to: suggestionId ? `/campaigns/${campaignId}/wiki/proposals` : pagePath });
      } catch {
        setThrowOpen(false);
        setActionError("Wayside Table couldn’t throw it away. The draft is still here. Try again.");
      }
    });

  // "Nothing to convert" → a stat block from scratch: this draft goes, and a
  // generate_statblock one takes its place (one draft per page).
  const writeStatBlock = () =>
    act("write", async () => {
      try {
        await discardLoreDraft(campaignId, entryId, draft.id);
        await startLoreDraft(campaignId, entryId, { mode: "generate_statblock" });
        setAttempt((n) => n + 1);
      } catch (e) {
        setActionError(`Wayside Table couldn’t start the stat block. ${e?.status && e.status < 500 ? e.message : "Try again."}`);
      }
    });

  /* ── Render ─────────────────────────────────────────────────────────────── */

  const back = (label) => (
    <div className="leafbar draft-bar">
      <Link className="btn btn--ghost btn--sm leafbar__back" to={pagePath}>
        <Icon name="back" /> {label}
      </Link>
    </div>
  );

  const opening = (
    <Doc className="qb qb-wiki draft" label={WIKI}>
      <Busy>Opening the draft…</Busy>
    </Doc>
  );
  const notOpened = (retry) => (
    <Doc className="qb qb-wiki draft" before={back(WIKI)} label={WIKI}>
      <Banner kind="warn" title="The draft didn’t open" actions={<Button onClick={retry}>Try again</Button>}>
        Something went wrong on our side. The draft and the page are both fine.
      </Banner>
    </Doc>
  );
  if (roleFailed) return notOpened(retryRole);
  if (!known) return opening;

  if (!gm) {
    return (
      <Doc className="qb qb-wiki draft">
        <Stop
          label={WIKI}
          voice="You have strayed from the path"
          plain="Drafts are the GM’s: what the LLM writes waits for them before it reaches the wiki."
          actions={
            <Link className="btn btn--primary" to={pagePath}>
              Back to the page
            </Link>
          }
        />
      </Doc>
    );
  }

  if (loaded.key !== loadKey) return opening;

  if (loaded.status === "failed") {
    const status = loaded.error?.status;
    if (status === 404 || status === 403) {
      return (
        <Doc className="qb qb-wiki draft" before={back(WIKI)} label={WIKI} title="This page isn’t here">
          <p className="muted">It may have been deleted.</p>
        </Doc>
      );
    }
    return notOpened(() => setAttempt((n) => n + 1));
  }

  const title = displayTitle(entry);

  if (!draft) {
    return (
      <Doc className="qb qb-wiki draft" before={back(title)} label={WIKI}>
        <p className="muted">
          {suggestionId
            ? `There is no suggestion for ${title} now. It was put in the page or thrown away.`
            : `There is no draft for ${title} now. It was approved or thrown away.`}
        </p>
      </Doc>
    );
  }

  const system = loaded.campaign?.game_system_ref?.short_name ?? loaded.campaign?.game_system ?? null;
  const sessionNo = (loaded.sessions ?? []).find((s) => s.id === draft.current_linked_session_id)?.number ?? null;
  const other = kind === "merge" ? (loaded.entries ?? []).find((e) => e.id === draft.source_proposal_id) : null;
  const who = draft.suggested_by?.name ?? null;
  const whose = who ? `${who}’s` : "Their";
  const words = draftWords(kind, { title, system, session: sessionNo, other: other ? displayTitle(other) : null, who });
  const isReady = draft.status === "ready";
  const isFailed = draft.status === "failed";
  const editable = isReady;
  const saveState = saving ? "saving" : saveFailed ? "failed" : dirty ? "dirty" : "saved";

  const links = loaded.read?.links ?? [];
  const resolveLink = (t) => {
    const l = links.find((x) => x.title.toLowerCase() === t.toLowerCase());
    if (!l) return null;
    if (l.state === "page") return { kind: "page", href: `/campaigns/${campaignId}/wiki/${l.entry_id}` };
    if (l.state === "wanted") return { kind: "wanted", title: l.title };
    if (l.state === "name") return { kind: "page", href: `/campaigns/${campaignId}/wiki/name/${encodeURIComponent(l.title)}` };
    return null;
  };
  const wantedHref = (t) => `/campaigns/${campaignId}/wiki/new?title=${encodeURIComponent(t)}`;

  /* The left side: the page as it is (for a suggestion, as its player reads it). */
  const herText = loaded.her?.entry?.text;
  const left =
    kind === "suggestion" ? (
      <>
        <h2 className="draft-cmp__h">The page as {who ?? "they"} reads it</h2>
        {herText != null ? (
          <div className="prose draft-cmp__read">
            <WikiText text={herText} idPrefix="d-her-" />
          </div>
        ) : (
          <p className="muted">The page isn’t shared with {who ?? "them"} now, so there is nothing of it to compare.</p>
        )}
      </>
    ) : (
      <>
        <h2 className="draft-cmp__h">{kind === "convert_stats" ? "The page’s text, unchanged" : "The page now"}</h2>
        <div className="prose draft-cmp__read">
          <WikiText text={entry.text ?? ""} resolveLink={resolveLink} wantedHref={wantedHref} idPrefix="d-now-" />
        </div>
      </>
    );

  /* The right side: the draft, or the stats it proposes. */
  const notesByKey = Object.fromEntries((draft.current_stats_notes ?? []).filter((n) => n?.key).map((n) => [n.key, n]));
  const statRows = Object.entries(draft.current_stats?.values ?? {});
  const setItem = (list, i, patch) => setForm((f) => ({ ...f, [list]: f[list].map((r, j) => (j === i ? { ...r, ...patch } : r)) }));
  const itemSees = (list, item, i, name) => (
    <div className="draft-row__sees">
      {item.visibility !== THEIRS && <AudiencePill audience={pillOf(item.visibility)} />}
      <SeesSelect
        label="Who sees it"
        value={item.visibility}
        disabled={!editable}
        theirs={item.audience && wordOf(item.audience) === THEIRS ? `Who ${who ?? "they"} chose` : null}
        onChange={(v) => setItem(list, i, { visibility: v })}
      />
      {editable && (
        <Button size="sm" variant="ghost" aria-label={`Leave out ${name}`} onClick={() => setForm((f) => ({ ...f, [list]: f[list].filter((_, j) => j !== i) }))}>
          Leave it out
        </Button>
      )}
    </div>
  );
  let right;
  if (statDraft && (kind === "convert_stats" || draft.current_stats != null)) {
    right = (
      <>
        <h2 className="draft-cmp__h">{kind === "convert_stats" ? "The stats, proposed" : "The stat block, proposed"}</h2>
        {isReady && section ? (
          <>
            {kind === "convert_stats" && statRows.length === 0 && (
              <p className="muted">It found no stats to map. Fill the fields in yourself, or throw the draft away.</p>
            )}
            {(section.groups ?? []).map((group) => (
              <fieldset key={group.key} className="draft-statgroup">
                <legend className="label">{group.label}</legend>
                <div className="draft-statgrid">
                  {(group.fields ?? []).map((f) => (
                    <StatInput
                      key={f.key}
                      field={f}
                      value={stats?.values?.[f.key]}
                      note={notesByKey[f.key]}
                      onChange={(next) => setStats((prev) => ({ values: { ...(prev?.values ?? {}), [f.key]: next }, visibility: prev?.visibility ?? "gm" }))}
                    />
                  ))}
                </div>
              </fieldset>
            ))}
            <div className="draft-sees">
              <SeesSelect
                label="Who sees the stats"
                value={stats?.visibility ?? "gm"}
                onChange={(v) => setStats((prev) => ({ values: { ...(prev?.values ?? {}) }, visibility: v }))}
              />
            </div>
          </>
        ) : statRows.length ? (
          <>
            {schemaNow.failed && !sheetDraft && (
              <InlineError>The game system’s field names didn’t load, so these are shown as they’re stored.</InlineError>
            )}
            <dl className="draft-raw">
              {statRows.map(([k, v]) => (
                <div key={k}>
                  <dt>
                    {draft.current_stats?.labels?.[k] ?? (schemaNow.value ? statFieldLabel(schemaNow.value, entryType, k) : k)}
                  </dt>
                  <dd>
                    {statText(v)}
                    {notesByKey[k] && <span className="faint"> · {sureWord(notesByKey[k].confidence)}</span>}
                  </dd>
                </div>
              ))}
            </dl>
          </>
        ) : isReady && schemaNow.failed ? (
          <InlineError>The game system’s field names didn’t load. Try again later, or throw the draft away.</InlineError>
        ) : (
          <p className="muted">{isReady ? "Loading the game system’s fields…" : "Nothing yet."}</p>
        )}
      </>
    );
  } else if (form.rows !== null && kind !== "suggestion") {
    const setRow = (i, patch) => setForm((f) => ({ ...f, rows: f.rows.map((r, j) => (j === i ? { ...r, ...patch } : r)) }));
    right = (
      <>
        <h2 className="draft-cmp__h">The stat block, proposed</h2>
        {form.rows.length === 0 ? (
          <p className="muted">No stat rows were written. Add them yourself, or send it back.</p>
        ) : (
          <ul className="draft-rows">
            {form.rows.map((r, i) => (
              <li key={i} className="draft-row">
                <Field label={`Row ${i + 1}: what`} value={r.label} disabled={!editable} onChange={(e) => setRow(i, { label: e.target.value })} />
                <Field label="Value" value={r.value} disabled={!editable} onChange={(e) => setRow(i, { value: e.target.value })} />
                <div className="draft-row__sees">
                  <AudiencePill audience={pillOf(r.visibility)} />
                  <SeesSelect label="Who sees it" value={r.visibility} disabled={!editable} onChange={(v) => setRow(i, { visibility: v })} />
                </div>
              </li>
            ))}
          </ul>
        )}
        {editable && (
          <Button size="sm" variant="ghost" onClick={() => setForm((f) => ({ ...f, rows: [...f.rows, { label: "", value: "", visibility: "gm" }] }))}>
            <Icon name="add" /> Add a row
          </Button>
        )}
      </>
    );
  } else {
    right = (
      <>
        <h2 className="draft-cmp__h">
          {kind === "suggestion" ? `${whose} change` : "The draft"}
          {isFailed && <span className="faint"> · can’t be edited while it has failed</span>}
        </h2>
        {kind !== "suggestion" && hasGmText(entry?.text) && <p className="muted">{GM_TEXT_KEPT}</p>}
        <Field label="Name" value={form.title} disabled={!editable} onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))} />
        {HAS_PRONOUNS.has(entryType) && (
          <PronounField
            value={form.pronouns}
            disabled={!editable}
            onChange={(pronouns) => setForm((f) => ({ ...f, pronouns }))}
          />
        )}
        <Textarea
          label="The text"
          hint="Markdown, and [[Title]] links a page."
          rows={14}
          className="draft-text"
          value={form.body}
          disabled={!editable}
          onChange={(e) => setForm((f) => ({ ...f, body: e.target.value }))}
        />
        {form.rows !== null && (form.rows.length > 0 || editable) && (
          <>
            <h3 className="draft-cmp__h">The facts</h3>
            {form.rows.length > 0 && (
              <ul className="draft-rows" aria-label="The facts">
                {form.rows.map((r, i) => (
                  <li key={r.id ?? `new-${i}`} className="draft-row">
                    <Field label={`Fact ${i + 1}: what`} value={r.label} maxLength={80} disabled={!editable} onChange={(e) => setItem("rows", i, { label: e.target.value })} />
                    <Field label="Value" value={r.value} maxLength={300} disabled={!editable} onChange={(e) => setItem("rows", i, { value: e.target.value })} />
                    {itemSees("rows", r, i, r.label || `fact ${i + 1}`)}
                  </li>
                ))}
              </ul>
            )}
            {editable && (
              <Button size="sm" variant="ghost" onClick={() => setForm((f) => ({ ...f, rows: [...f.rows, { label: "", value: "", visibility: "gm" }] }))}>
                <Icon name="add" /> Add a fact
              </Button>
            )}
          </>
        )}
        {form.events?.length > 0 && (
          <>
            <h3 className="draft-cmp__h">The timeline</h3>
            <ul className="draft-rows" aria-label="The timeline">
              {form.events.map((e, i) => (
                <li key={e.id} className="draft-row">
                  <div>
                    <strong>{e.title}</strong>
                    {e.details && <p className="muted">{e.details}</p>}
                  </div>
                  {itemSees("events", e, i, e.title)}
                </li>
              ))}
            </ul>
          </>
        )}
      </>
    );
  }

  return (
    <Doc
      className="qb qb-wiki draft"
      before={
        <div className="leafbar draft-bar">
          <Link className="btn btn--ghost btn--sm leafbar__back" to={pagePath}>
            <Icon name="back" /> {title}
          </Link>
          {editable && (
            <span className="leafbar__end">
              <SaveLine state={saveState} at={savedAt} onRetry={() => setSaveNonce((n) => n + 1)} />
            </span>
          )}
        </div>
      }
      label={`A draft · ${words.label}`}
      title={words.heading}
      lead={words.line}
    >
      <div className="draft-status">
        <DraftStatus
          draft={draft}
          kind={kind}
          stalled={stalled}
          pollError={pollError}
          tooSoon={tooSoon}
          busy={busy}
          approveFailed={approveFailed}
          pageMoved={pageMoved}
          onApprove={approve}
          onCheck={checkAgain}
          onReset={reset}
          onRetry={retry}
          onThrow={() => setThrowOpen(true)}
          onWrite={writeStatBlock}
        />
        {actionError && <InlineError>{actionError}</InlineError>}
      </div>

      {kind === "suggestion" && (
        <Section title="What changed" first>
          {draft.page_changed_since && (
            <p className="faint draft-note">
              The page has changed since {who ?? "they"} suggested this. The lines below are against the page as it is now.
            </p>
          )}
          <WhatChanged before={herText} after={form.body} who={who ?? "the player"} besides={besidesText(form, loaded.her?.entry, entryType)} />
        </Section>
      )}

      {kind !== "suggestion" && !statDraft && draft.page_changed_since && (
        <p className="faint draft-note">
          The page has changed since this draft was written. Accepting the draft puts it in place of the page as it is now.
        </p>
      )}

      <div className="draft-cmp">
        <div className="draft-cmp__side">{left}</div>
        <div className="draft-cmp__side">{right}</div>
      </div>

      {isReady && kind !== "suggestion" && ai.on && (
        <Section title="Send it back">
          <Textarea
            label="What should change?"
            rows={2}
            placeholder={
              kind === "convert_stats"
                ? "What did it read wrong? For example: the speed is 25 feet."
                : "For example: shorter, and keep the wren."
            }
            value={comments}
            onChange={(e) => setComments(e.target.value)}
          />
          <div className="row-wrap">
            <Button onClick={sendBack} busy={busy === "send"} disabled={Boolean(ai.writing) || !comments.trim() || (busy && busy !== "send")}>
              Send it back
            </Button>
          </div>
          <AiNeeds reason={ai.writing} />
        </Section>
      )}

      <div className="form__acts draft-acts">
        <Button variant="primary" onClick={approve} busy={busy === "approve"} disabled={!isReady || Boolean(busy && busy !== "approve")}>
          {words.approve}
        </Button>
        <Button variant="ghost" onClick={() => setThrowOpen(true)} disabled={Boolean(busy)}>
          {kind === "suggestion" ? "Throw the suggestion away" : "Throw the draft away"}
        </Button>
        <Link className="btn btn--ghost" to={pagePath}>
          Back to the page
        </Link>
      </div>

      <Modal
        open={throwOpen}
        onClose={() => setThrowOpen(false)}
        title={kind === "suggestion" ? "Throw this suggestion away?" : "Throw this draft away?"}
        tier="confirm"
        confirmLabel="Throw it away"
        confirmVariant="danger"
        busy={busy === "throw"}
        onConfirm={throwAway}
      >
        <p>
          {kind === "suggestion"
            ? `${whose} suggestion goes, and the page stays as it is.`
            : "The draft and your changes to it go. The page stays as it is."}
        </p>
      </Modal>
    </Doc>
  );
}
