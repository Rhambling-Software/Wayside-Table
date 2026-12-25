/**
 * Suggestions — Suggested wiki updates, the GM's whole queue (WIKI-10, lane 8
 * PR P4, #734, 6c:708-765). `/campaigns/:id/wiki/proposals`, the address the
 * server builds (`attention_service`, `notification_service`) and J5 follows.
 *
 * Replaces `WikiProposals.jsx`. Three reads, all GM-only on the server:
 *   - `GET /lore/proposals` — a new page, or an **Update** to a page that
 *     exists (`proposed_for_entry_id`), from a session's recording, or a new
 *     page a player suggested (`created_by` is theirs);
 *   - `GET /lore/suggestions` — a player's edit to an existing page, where
 *     players suggest (IS-054, D233): a draft, read on the draft page;
 *   - `GET /lore/relationships/proposals`.
 *
 * Where each session's suggestions stand comes first (IS-002): the last two
 * played sessions' `lore_generation_status` and waiting count (read one by
 * one: the session list does not carry them), and the next one, not yet
 * played. It is a nudge — if it can't be read, it isn't drawn.
 *
 * Each row names where its button goes before it is pressed (#385): a new
 * page is added in place, and leaves a receipt with a way to it; an update or
 * a player's change opens a draft to read first. One action runs at a time,
 * and every other button waits (WK-196); a failure is said on the row that
 * failed (WK-195). Discarding asks (D12): a new page goes to the trash, and the
 * rest is gone for good.
 *
 * A player is told the queue is the GM's, and nothing is fetched.
 *
 * **Not drawn here, for want of a field:** the drawing's "heard at 0:31:10"
 * (a proposal carries no timestamp in the recording) and "Probably Odile
 * Marsh" with Merge into / Keep both on a new page (the server does not say
 * a proposal may be a page that exists). Both are in this PR's report.
 */

import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Doc,
  Field,
  InlineError,
  Modal,
  Section,
  Select,
  Stop,
  Textarea,
} from "../../ui/index.js";
import { listWords } from "../../ui/AudiencePicker/audience.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import {
  approveLoreEntry,
  applyFactSuggestion,
  approveRelationship,
  deleteLoreEntry,
  deleteRelationship,
  discardLoreDraft,
  dismissFactSuggestion,
  fetchFactSuggestions,
  fetchLoreEntries,
  fetchLoreProposals,
  fetchLoreSuggestions,
  fetchMembers,
  fetchRelationshipProposals,
  startLoreDraft,
  undoFactSuggestion,
  updateLoreEntry,
} from "../../api/campaigns.js";
import { fetchSession, fetchSessions } from "../../api/sessions.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { WikiText } from "../../wiki/WikiText.jsx";
import { WIKI_GROUPS, groupOfType, typesInGroup } from "../../wiki/entryGroups.js";
import { HAS_PRONOUNS } from "../../wiki/editorText.js";
import { FactQuote, STATUS_VALUES, factsMayHaveChanged } from "../../wiki/FactSuggestions.jsx";
import { SUGGESTED_WIKI_UPDATES } from "../../vocabulary.js";
import "./Suggestions.css";

const LABEL = "Running it";

/* ── Where each session's suggestions stand (IS-002) ─────────────────────── */

const RUNNING = new Set(["pending", "extracting", "matching"]);

export function stageOf(session) {
  if (!session) return null;
  if (session.status !== "completed" && !session.has_summary && !session.summary) {
    return { text: "Not yet: it hasn’t been played", tone: "faint" };
  }
  const status = session.lore_generation_status;
  if (RUNNING.has(status)) return { text: "Being read", tone: "" };
  if (status === "failed") return { text: "It didn’t finish", tone: "warn" };
  if (status === "ready") {
    const n = session.wiki_suggestion_count;
    if (n === 0) return { text: "All reviewed", tone: "good" };
    return { text: n == null ? "Ready" : `Ready · ${n}`, tone: "good" };
  }
  return { text: "Not looked for yet", tone: "faint" };
}

async function readStages(campaignId) {
  const sessions = (await fetchSessions(campaignId)) ?? [];
  const played = sessions
    .filter((s) => s.status === "completed" || s.has_summary)
    .sort((a, b) => b.number - a.number)
    .slice(0, 2);
  const next = sessions
    .filter((s) => s.status !== "completed" && s.status !== "cancelled" && !s.has_summary)
    .sort((a, b) => a.number - b.number)[0];
  const detail = await Promise.all(played.map((s) => fetchSession(s.id)));
  return [...detail, ...(next ? [next] : [])].map((s) => ({
    id: s.id,
    number: s.number,
    stage: stageOf(s),
    facts: s.fact_suggestions_waiting ?? 0,
  }));
}

function Stages({ stages }) {
  if (!stages?.length) return null;
  return (
    <ul className="sugg-stages" aria-label="Where each session’s suggestions stand">
      {stages.map((s) => (
        <li key={s.id}>
          <b>Session {s.number}</b> <span className={s.stage.tone === "faint" ? "faint" : undefined}>{s.stage.text}</span>
          {s.facts > 0 && (
            <>
              {" · "}
              <span className="sugg-stages__facts">{factsMayHaveChanged(s.facts)}</span>
            </>
          )}
        </li>
      ))}
    </ul>
  );
}

/* ── Editing one first (WK-193) ───────────────────────────────────────────── */

function EditFirst({ proposal, onSaved, onCancel, campaignId }) {
  const [form, setForm] = useState({
    entry_type: proposal.entry_type,
    title: proposal.title ?? "",
    pronouns: proposal.pronouns ?? "",
    text: proposal.text ?? proposal.body ?? "",
  });
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(null);

  const save = async (e) => {
    e.preventDefault();
    setSaving(true);
    setFailed(null);
    try {
      const updated = await updateLoreEntry(campaignId, proposal.id, {
        entry_type: form.entry_type,
        title: form.title.trim(),
        pronouns: HAS_PRONOUNS.has(form.entry_type) ? form.pronouns.trim() || null : null,
        text: form.text,
      });
      onSaved(updated);
    } catch (err) {
      setFailed(err?.status && err.status < 500 ? err.message : "Wayside Table couldn’t save your changes. Try again.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="sugg-edit" onSubmit={save}>
      <div className="sugg-edit__fields">
        <Select label="Kind" value={form.entry_type} onChange={(e) => setForm({ ...form, entry_type: e.target.value })}>
          {WIKI_GROUPS.map((g) => {
            const types = typesInGroup(g);
            return types.length ? (
              <optgroup key={g} label={g}>
                {types.map((t) => (
                  <option key={t} value={t}>
                    {ENTRY_TYPE_LABELS[t] ?? t}
                  </option>
                ))}
              </optgroup>
            ) : null;
          })}
        </Select>
        <Field label="Name" required value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
        {HAS_PRONOUNS.has(form.entry_type) && (
          <Field label="Pronouns" value={form.pronouns} onChange={(e) => setForm({ ...form, pronouns: e.target.value })} />
        )}
      </div>
      <Textarea label="The text" rows={5} value={form.text} onChange={(e) => setForm({ ...form, text: e.target.value })} />
      {failed && <InlineError>{failed}</InlineError>}
      <div className="row-wrap">
        <Button type="submit" size="sm" variant="primary" busy={saving}>
          Save
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel} disabled={saving}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

/* ── The page ────────────────────────────────────────────────────────────── */

export default function Suggestions() {
  const { id: campaignId } = useParams();
  const navigate = useNavigate();
  const { gm, known, failed: roleFailed, retry: retryRole } = useIsGm(campaignId);
  const at = (suffix) => `/campaigns/${campaignId}${suffix}`;

  const [loaded, setLoaded] = useState({ key: null });
  const [attempt, setAttempt] = useState(0);
  const [proposals, setProposals] = useState([]);
  const [suggestions, setSuggestions] = useState([]);
  const [rels, setRels] = useState([]);
  const [stages, setStages] = useState({ key: null, list: null });

  const [busy, setBusy] = useState(null); // {id, action}
  const [failures, setFailures] = useState({}); // {[id]: {action, message}}
  const [editing, setEditing] = useState(null);
  const [receipt, setReceipt] = useState(null); // {id, title, group}
  const [asking, setAsking] = useState(null); // {kind: "page"|"suggestion"|"rel", item}
  const [facts, setFacts] = useState([]); // fact suggestions, each with phase "pending" | "used"
  const [changing, setChanging] = useState(null); // {id, value}
  const [focusKey, setFocusKey] = useState(null);

  // After a button that replaces itself, put focus on the thing that took its place.
  useEffect(() => {
    if (!focusKey) return;
    const el = document.querySelector(`[data-focus-key="${focusKey}"]`);
    if (el) {
      el.focus();
      setFocusKey(null);
    }
  }, [focusKey, facts, changing]);

  useEffect(() => {
    if (!known || !gm) return undefined;
    let live = true;
    const key = `${campaignId}|${attempt}`;
    Promise.all([
      fetchLoreProposals(campaignId),
      fetchLoreSuggestions(campaignId),
      fetchRelationshipProposals(campaignId),
      fetchFactSuggestions(campaignId),
      fetchLoreEntries(campaignId).catch(() => []),
      fetchMembers(campaignId).catch(() => []),
      fetchSessions(campaignId).catch(() => []),
    ])
      .then(([p, s, r, f, entries, members, sessions]) => {
        if (!live) return;
        setProposals(p ?? []);
        setSuggestions(s ?? []);
        setRels(r ?? []);
        setFacts((f?.suggestions ?? []).map((x) => ({ ...x, phase: "pending" })));
        setLoaded({ key, status: "done", entries: entries ?? [], members: members ?? [], sessions: sessions ?? [] });
      })
      .catch(() => live && setLoaded({ key, status: "failed" }));
    readStages(campaignId)
      .then((list) => live && setStages({ key: campaignId, list }))
      .catch(() => live && setStages({ key: campaignId, list: null }));
    return () => {
      live = false;
    };
  }, [campaignId, known, gm, attempt]);

  const entryById = useMemo(() => Object.fromEntries((loaded.entries ?? []).map((e) => [e.id, e])), [loaded.entries]);

  if (known && !gm) {
    return (
      <Doc className="qb qb-wiki sugg">
        <Stop
          label={LABEL}
          voice="You have strayed from the path"
          plain={`${SUGGESTED_WIKI_UPDATES} are the GM’s to review. Anything you suggest waits there for them.`}
          actions={
            <Link className="btn btn--primary" to={at("/wiki")}>
              Back to the wiki
            </Link>
          }
        />
      </Doc>
    );
  }

  const head = (count) => ({ label: LABEL, title: count == null ? SUGGESTED_WIKI_UPDATES : `${SUGGESTED_WIKI_UPDATES} · ${count}` });

  if (!roleFailed && (!known || loaded.key !== `${campaignId}|${attempt}`)) {
    return (
      <Doc className="qb qb-wiki sugg" {...head(null)}>
        <Busy>Loading the suggestions…</Busy>
      </Doc>
    );
  }

  if (roleFailed || loaded.status === "failed") {
    return (
      <Doc className="qb qb-wiki sugg" {...head(null)}>
        <Banner
          kind="warn"
          title="The suggestions didn’t load"
          actions={<Button onClick={roleFailed ? retryRole : () => setAttempt((n) => n + 1)}>Try again</Button>}
        >
          They are all still there.
        </Banner>
      </Doc>
    );
  }

  const waitingFacts = facts.filter((f) => f.phase === "pending");
  const total = proposals.length + suggestions.length + rels.length + waitingFacts.length;
  const pages = proposals.length + suggestions.length;
  const nameOf = (userId) => {
    const m = (loaded.members ?? []).find((x) => x.user_id === userId);
    return m?.display_name ?? m?.name ?? null;
  };
  const sessionNo = (id) => (loaded.sessions ?? []).find((s) => s.id === id)?.number ?? null;
  const day = (iso) => (iso ? new Date(iso).toLocaleDateString([], { weekday: "long" }) : "");
  const off = busy !== null;

  const run = async (id, action, fn) => {
    if (busy) return;
    setBusy({ id, action });
    setFailures((prev) => ({ ...prev, [id]: null }));
    try {
      await fn();
    } catch (err) {
      setFailures((prev) => ({ ...prev, [id]: { action, message: err?.status && err.status < 500 ? err.message : null } }));
    } finally {
      setBusy(null);
    }
  };
  const isBusy = (id, action) => busy?.id === id && busy.action === action;
  const failure = (id) => {
    const f = failures[id];
    if (!f) return null;
    const words = {
      add: "Wayside Table couldn’t add it. The suggestion is still here. Try again.",
      merge: "The merge didn’t start. The suggestion is still here. Try again.",
      discard: "Wayside Table couldn’t discard it. Try again.",
      use: "Wayside Table couldn’t write it. The suggestion is still here. Try again.",
      undo: "Wayside Table couldn’t undo it. Try again.",
      dismiss: "Wayside Table couldn’t set it aside. Try again.",
    }[f.action];
    return (
      <InlineError>
        {words}
        {f.message ? ` (${f.message})` : ""}
      </InlineError>
    );
  };

  const addPage = (p) =>
    run(p.id, "add", async () => {
      const approved = await approveLoreEntry(campaignId, p.id);
      setProposals((prev) => prev.filter((x) => x.id !== p.id));
      setReceipt({ id: approved.id, title: approved.title, group: groupOfType(approved.entry_type) });
    });

  const reviewMerge = (p) =>
    run(p.id, "merge", async () => {
      await startLoreDraft(campaignId, p.proposed_for_entry_id, { sourceProposalId: p.id });
      navigate(at(`/wiki/${p.proposed_for_entry_id}/draft`));
    });

  const confirmDiscard = async () => {
    const { kind, item } = asking;
    setAsking(null);
    await run(item.id, "discard", async () => {
      if (kind === "page") {
        await deleteLoreEntry(campaignId, item.id);
        setProposals((prev) => prev.filter((x) => x.id !== item.id));
      } else if (kind === "suggestion") {
        await discardLoreDraft(campaignId, item.lore_entry_id, item.id);
        setSuggestions((prev) => prev.filter((x) => x.id !== item.id));
      } else {
        await deleteRelationship(campaignId, item.id);
        setRels((prev) => prev.filter((x) => x.id !== item.id));
      }
    });
  };

  const addRel = (r) =>
    run(r.id, "add", async () => {
      await approveRelationship(campaignId, r.id);
      setRels((prev) => prev.filter((x) => x.id !== r.id));
    });

  const patchFact = (id, patch) => setFacts((prev) => prev.map((x) => (x.id === id ? { ...x, ...patch } : x)));

  const writeFact = (f, value) =>
    run(f.id, "use", async () => {
      await applyFactSuggestion(campaignId, f.id, value);
      patchFact(f.id, { phase: "used", usedValue: value ?? f.value });
      setChanging(null);
      setFocusKey(`${f.id}:undo`);
    });

  const undoFact = (f) =>
    run(f.id, "undo", async () => {
      await undoFactSuggestion(campaignId, f.id);
      patchFact(f.id, { phase: "pending", usedValue: undefined });
      setFocusKey(`${f.id}:use`);
    });

  const dismissFact = (f) =>
    run(f.id, "dismiss", async () => {
      await dismissFactSuggestion(campaignId, f.id);
      const at = facts.findIndex((x) => x.id === f.id);
      const next = facts.find((x, i) => i > at && x.phase === "pending") ?? facts.find((x, i) => i < at && x.phase === "pending");
      setFacts((prev) => prev.filter((x) => x.id !== f.id));
      setChanging(null);
      setFocusKey(next ? `${next.id}:use` : "facts-group");
    });

  const factRow = (f) => {
    const who = `${f.label} ${f.value} for ${f.entry.title}`;
    if (f.phase === "used") {
      return (
        <li key={f.id} className="fsug-row fsug-row--done">
          <p role="status">
            {f.label} is now <b>{f.usedValue}</b>.
          </p>
          <Button
            size="sm"
            variant="ghost"
            aria-label={`Undo: ${f.label} ${f.usedValue} for ${f.entry.title}`}
            data-focus-key={`${f.id}:undo`}
            onClick={() => undoFact(f)}
            busy={isBusy(f.id, "undo")}
            disabled={off && !isBusy(f.id, "undo")}
          >
            Undo
          </Button>
          {failure(f.id)}
        </li>
      );
    }
    const editingThis = changing?.id === f.id;
    return (
      <li key={f.id} className={`fsug-row${busy?.id === f.id ? " sugg-prop--busy" : ""}`}>
        <div className="fsug-row__fact">{f.label}</div>
        <div className="fsug-row__main">
          <div className="fsug-row__val">
            {f.old_value ? (
              <span className="fsug-row__old">{f.old_value}</span>
            ) : (
              <span className="fsug-row__old faint" aria-label="empty">
                —
              </span>
            )}
            {/* The arrow travels with the new value, so a long one wraps as a whole. */}
            <span className="fsug-row__to">
              <span className="faint" aria-hidden="true">
                →
              </span>
              <span className="fsug-row__new">{f.value}</span>
            </span>
          </div>
          {f.written && f.old_value && <div className="faint fsug-row__wrote">You wrote “{f.old_value}”.</div>}
          <FactQuote suggestion={f} sessionHref={f.session ? `/sessions/${f.session.id}` : undefined} />
          {editingThis ? (
            <form
              className="fsug-edit"
              onSubmit={(e) => {
                e.preventDefault();
                const v = changing.value.trim();
                if (v) writeFact(f, v);
              }}
            >
              {f.label.toLowerCase() === "status" ? (
                <Select
                  label={f.label}
                  value={changing.value}
                  onChange={(e) => setChanging({ id: f.id, value: e.target.value })}
                  data-focus-key={`${f.id}:edit`}
                >
                  {STATUS_VALUES.map((v) => (
                    <option key={v} value={v}>
                      {v}
                    </option>
                  ))}
                </Select>
              ) : (
                <Field
                  label={f.label}
                  value={changing.value}
                  onChange={(e) => setChanging({ id: f.id, value: e.target.value })}
                  data-focus-key={`${f.id}:edit`}
                />
              )}
              <Button
                type="submit"
                size="sm"
                variant="primary"
                aria-label={`Save: ${f.label} for ${f.entry.title}`}
                busy={isBusy(f.id, "use")}
                disabled={(off && !isBusy(f.id, "use")) || !changing.value.trim()}
              >
                Save
              </Button>
              <Button
                size="sm"
                variant="ghost"
                aria-label={`Cancel: ${f.label} for ${f.entry.title}`}
                disabled={off}
                onClick={() => {
                  setChanging(null);
                  setFocusKey(`${f.id}:change`);
                }}
              >
                Cancel
              </Button>
            </form>
          ) : (
            <div className="row-wrap fsug-row__acts">
              <Button
                size="sm"
                variant="primary"
                aria-label={`Use it: ${who}`}
                data-focus-key={`${f.id}:use`}
                onClick={() => writeFact(f)}
                busy={isBusy(f.id, "use")}
                disabled={off && !isBusy(f.id, "use")}
              >
                Use it
              </Button>
              <Button
                size="sm"
                aria-label={`Change it…: ${f.label} for ${f.entry.title}`}
                data-focus-key={`${f.id}:change`}
                onClick={() => {
                  setChanging({ id: f.id, value: f.value });
                  setFocusKey(`${f.id}:edit`);
                }}
                disabled={off}
              >
                Change it…
              </Button>
              <Button
                size="sm"
                variant="ghost"
                aria-label={`Not this one: ${who}`}
                onClick={() => dismissFact(f)}
                busy={isBusy(f.id, "dismiss")}
                disabled={off && !isBusy(f.id, "dismiss")}
              >
                Not this one
              </Button>
            </div>
          )}
          {failure(f.id)}
        </div>
      </li>
    );
  };

  // One card per page, in the order the server sent them.
  const factCards = [];
  for (const f of facts) {
    let card = factCards.find((c) => c.entry.id === f.entry.id);
    if (!card) factCards.push((card = { entry: f.entry, rows: [] }));
    card.rows.push(f);
  }

  const pageLink = (id, fallback) =>
    entryById[id] ? (
      <Link className="linkish" to={at(`/wiki/${id}`)}>
        {entryById[id].title}
      </Link>
    ) : (
      <b>{fallback ?? "a page"}</b>
    );

  const proposalRow = (p) => {
    const update = Boolean(p.proposed_for_entry_id);
    const who = p.created_by ? nameOf(p.created_by) : null;
    const session = sessionNo(p.linked_session_id);
    return (
      <li key={p.id} className={`sugg-prop${busy?.id === p.id ? " sugg-prop--busy" : ""}`}>
        <div className="sugg-prop__top">
          <Chip kind={update || who ? "warn" : "default"}>{update ? "Update" : who ? `${who} suggests` : "New page"}</Chip>{" "}
          <span className="faint">{ENTRY_TYPE_LABELS[p.entry_type] ?? p.entry_type}</span> <b>{p.title}</b>
          {p.pronouns && <span className="faint"> ({p.pronouns})</span>}
        </div>
        {update && (
          <p className="faint sugg-prop__note">
            Merged into {pageLink(p.proposed_for_entry_id)} for you to read before it changes the page.
          </p>
        )}
        {editing === p.id ? (
          <EditFirst
            campaignId={campaignId}
            proposal={p}
            onCancel={() => setEditing(null)}
            onSaved={(updated) => {
              setProposals((prev) => prev.map((x) => (x.id === p.id ? { ...x, ...updated } : x)));
              setEditing(null);
            }}
          />
        ) : (
          <>
            <div className="sugg-prop__body">
              <WikiText text={p.text ?? p.body ?? ""} idPrefix={`s-${p.id}-`} />
            </div>
            <div className="faint sugg-prop__src">
              {who ? `From ${who}${p.created_at ? `, ${day(p.created_at)}` : ""}` : session ? `Session ${session}` : "From a session’s recording"}
            </div>
            <div className="row-wrap sugg-prop__acts">
              {update ? (
                <Button size="sm" variant="primary" onClick={() => reviewMerge(p)} busy={isBusy(p.id, "merge")} disabled={off && !isBusy(p.id, "merge")}>
                  {isBusy(p.id, "merge") ? "Preparing the merge…" : "Review the merge…"}
                </Button>
              ) : (
                <Button size="sm" variant="primary" onClick={() => addPage(p)} busy={isBusy(p.id, "add")} disabled={off && !isBusy(p.id, "add")}>
                  {isBusy(p.id, "add") ? "Adding…" : "Add it"}
                </Button>
              )}
              <Button size="sm" variant="ghost" onClick={() => setEditing(p.id)} disabled={off}>
                Edit first
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setAsking({ kind: "page", item: p })} busy={isBusy(p.id, "discard")} disabled={off && !isBusy(p.id, "discard")}>
                Discard
              </Button>
            </div>
          </>
        )}
        {failure(p.id)}
      </li>
    );
  };

  const suggestionRow = (s) => {
    // Staged only when the player changed them (#1717).
    const staged = [s.current_sidebar_fields != null && "facts", s.current_timeline_events != null && "timeline"].filter(Boolean);
    const who = s.suggested_by?.name ?? "A player";
    const href = at(`/wiki/${s.lore_entry_id}/draft?suggestion=${s.id}`);
    return (
      <li key={s.id} className={`sugg-prop${busy?.id === s.id ? " sugg-prop--busy" : ""}`}>
        <div className="sugg-prop__top">
          <Chip kind="warn">{who} suggests</Chip>{" "}
          <span className="faint">{ENTRY_TYPE_LABELS[s.entry_type] ?? s.entry_type}</span> <b>{s.entry_title}</b>
        </div>
        <p className="faint sugg-prop__note">
          A change to {pageLink(s.lore_entry_id, s.entry_title)} for you to read before it changes the page.
          {staged.length ? ` It includes changes to the ${listWords(staged)}.` : ""}
          {s.page_changed_since ? " The page has changed since." : ""}
        </p>
        <div className="faint sugg-prop__src">
          From {who}
          {s.updated_at ? `, ${day(s.updated_at)}` : ""}
        </div>
        <div className="row-wrap sugg-prop__acts">
          {off ? (
            <Button size="sm" variant="primary" disabled>
              Review the merge…
            </Button>
          ) : (
            <Link className="btn btn--sm btn--primary" to={href}>
              Review the merge…
            </Link>
          )}
          <Button size="sm" variant="ghost" onClick={() => setAsking({ kind: "suggestion", item: s })} busy={isBusy(s.id, "discard")} disabled={off && !isBusy(s.id, "discard")}>
            Discard
          </Button>
        </div>
        {failure(s.id)}
      </li>
    );
  };

  const relRow = (r) => (
    <li key={r.id} className="sugg-rel">
      <span className="sugg-rel__what">
        {pageLink(r.from_entry_id, r.from_entry_title)} <Chip>{r.relation_label}</Chip> {pageLink(r.to_entry_id, r.to_entry_title)}
        {r.inverse_label && <span className="faint sugg-rel__back"> · the other way: {r.inverse_label}</span>}
      </span>
      <span className="row-wrap sugg-rel__acts">
        <Button size="sm" variant="primary" onClick={() => addRel(r)} busy={isBusy(r.id, "add")} disabled={off && !isBusy(r.id, "add")}>
          {isBusy(r.id, "add") ? "Adding…" : "Add it"}
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setAsking({ kind: "rel", item: r })} busy={isBusy(r.id, "discard")} disabled={off && !isBusy(r.id, "discard")}>
          Discard
        </Button>
      </span>
      {failure(r.id)}
    </li>
  );

  const askTitle = asking?.kind === "rel" ? "Discard this relationship?" : "Discard this suggestion?";
  const askBody =
    asking?.kind === "rel"
      ? `“${asking.item.from_entry_title ?? "1 page"} ${asking.item.relation_label} ${asking.item.to_entry_title ?? "another"}” goes for good.`
      : asking?.kind === "suggestion"
        ? `${asking.item.suggested_by?.name ?? "Their"} change to ${asking.item.entry_title} goes for good, and the page stays as it is.`
        : asking
          ? `“${asking.item.title}” moves to the trash, where you can restore it.`
          : "";

  return (
    <Doc className="qb qb-wiki sugg" {...head(total)}>
      {stages.key === campaignId && <Stages stages={stages.list} />}

      {receipt && (
        <Banner
          kind="quiet"
          title={`${receipt.title} is in the wiki`}
          actions={
            <Link className="btn btn--sm" to={at(`/wiki/${receipt.id}`)}>
              Open it
            </Link>
          }
        >
          {receipt.group ? `Added to ${receipt.group}.` : "Added."}
        </Banner>
      )}

      {total === 0 && facts.length === 0 ? (
        <p className="muted sugg-empty">
          Nothing suggested. Suggestions arrive when a session’s recording is summarized or a player suggests a change.
        </p>
      ) : (
        <>
          {pages > 0 && (
            <Section title={`Pages · ${pages}`}>
              <ul className="sugg-props">
                {proposals.map(proposalRow)}
                {suggestions.map(suggestionRow)}
              </ul>
            </Section>
          )}
          {facts.length > 0 && (
            <div tabIndex={-1} data-focus-key="facts-group" className="fsug-group">
              <Section title={waitingFacts.length ? `Facts that may have changed · ${waitingFacts.length}` : "Facts that may have changed"}>
                <ul className="fsug-cards">
                  {factCards.map((c) => (
                    <li key={c.entry.id} className="fsug-card">
                      <div className="fsug-card__top">
                        <Link className="linkish fsug-card__name" to={at(`/wiki/${c.entry.id}`)}>
                          {c.entry.title}
                        </Link>
                        <span className="faint">{c.entry.type_label}</span>
                      </div>
                      <ul className="fsug-rows">{c.rows.map(factRow)}</ul>
                    </li>
                  ))}
                </ul>
              </Section>
            </div>
          )}
          {rels.length > 0 && (
            <Section title={`Relationships · ${rels.length}`}>
              <ul className="sugg-rels">{rels.map(relRow)}</ul>
            </Section>
          )}
        </>
      )}

      <Modal
        open={asking !== null}
        onClose={() => setAsking(null)}
        title={askTitle}
        tier="confirm"
        confirmLabel="Discard it"
        confirmVariant="danger"
        onConfirm={confirmDiscard}
      >
        <p>{askBody}</p>
      </Modal>
    </Doc>
  );
}
