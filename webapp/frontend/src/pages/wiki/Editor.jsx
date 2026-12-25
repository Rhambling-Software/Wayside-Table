/**
 * Editor — the wiki's editor, and a new page (WIKI-7, WIKI-8, D72, lane 8
 * PR P3, #734). `/campaigns/:id/wiki/:entryId/edit` and
 * `/campaigns/:id/wiki/new`. Replaces the old `WikiArticle.jsx` edit form and
 * `WikiNewEntry.jsx`.
 *
 * **The one rule this page exists to get right: a save is only ever the
 * writer's own copy, edited.** The text in the editor is `entry.text` from
 * `GET /lore/:id` — the server's `render_for` of the page **for this
 * reader**, every block she is outside of already gone without a trace —
 * read fresh, and never with "See it as" (a GM seeing it as Priya who then
 * saved that copy would be deleting her own GM blocks). A save sends that
 * text back, edited, as `text` (`savePayload` in `wiki/editorText.js`), and
 * the server's `merge_edit` puts back every block she can't see, where it
 * was. Nothing here rebuilds a body from parts or holds any text it was not
 * given. `Editor.test.jsx` pins this down for a GM and for a player, and
 * the backend's `test_wiki_links_api.py` pins the server's half (the player's
 * save, and a player's "Keep mine" after someone else saved).
 *
 * **Saving** (D58, IS-047, IS-049): the text is kept on this device as it is
 * typed (per person — a GM's draft holds her GM blocks), and Save (or
 * Ctrl+S) sends one request with everything that changed — the text, the
 * fields, the facts and the timeline — and `base_version_id`. A save that
 * started from an older version is a 409 carrying the page as it now is, for
 * this reader: she sees both and chooses (merge by hand, use theirs, keep
 * mine). A save is explicit rather than every second, because every save is
 * a version in History and, where players suggest, a suggestion in the GM's
 * queue.
 *
 * **One section** (IS-048): `?section=N` edits that heading's section alone
 * (`GET …/sections/N`, saved with `section`), with nothing else of the page.
 *
 * **D72**: a name another page already has is a 409 of its own shape
 * (`clash`); the banner says what the two pages will be called before
 * anything changes, and one press does it.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import {
  AudienceControl,
  Banner,
  Busy,
  Button,
  Doc,
  Field,
  Fold,
  Icon,
  InlineError,
  Section,
  Select,
  toWire,
  useAsync,
  useLeaveGuard,
} from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { useRoster } from "../discussions/useTalk.js";
import { usePhone } from "../table/usePhone.js";
import {
  applyFactSuggestion,
  createLoreEntry,
  deleteLoreImage,
  dismissFactSuggestion,
  fetchSuggestedFacts,
  fetchLoreEntries,
  fetchLoreEntry,
  fetchLoreOwners,
  fetchLoreSection,
  fetchMembers,
  fetchWikiSettings,
  fetchWikiTemplates,
  updateLoreEntry,
} from "../../api/campaigns.js";
import { MakeSheetButton } from "../sheet/MakeSheet.jsx";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { WIKI_GROUPS, typesInGroup } from "../../wiki/entryGroups.js";
import { displayTitle } from "../../wiki/PreviewCard.jsx";
import {
  HAS_PRONOUNS,
  draftFrom,
  draftKey,
  findSection,
  blankCells,
  rebaseDraft,
  rowsOnWire,
  savePayload,
  sectionAnchor,
} from "../../wiki/editorText.js";
import { OPEN_THE_SHEET, WIKI } from "../../vocabulary.js";
import { WorldCell, useWorldContext } from "../../wiki/TimelineWorld.jsx";
import { FactQuote } from "../../wiki/FactSuggestions.jsx";
import { focusSoon } from "../../utils/focusSoon.js";
import EditorPane from "./EditorPane.jsx";
import FillCompany from "./FillCompany.jsx";
import { Bundle, LinkChoice, RolledMark, RollRest, RowDice, WORDS as FILL } from "./FillParts.jsx";
import { useFill } from "./useFill.js";
import { anyRollable, isLinkFact, isRollable } from "../../wiki/fillData.js";
import { applyCompany, settleTyped, withSavedFacts } from "../../wiki/fillRows.js";
import { LinkSuggestions, OwnerManager, PagePicture, RelationshipManager, RowsEditor } from "./EditorParts.jsx";
import PronounField from "../../components/PronounField.jsx";
import { afterRowsChange, changeKindFacts, dismissedLabels, filledCount, withArticle } from "../../wiki/infobox.js";
import "./Editor.css";

const FACT_COLUMNS = [
  { key: "label", label: "Fact" },
  { key: "value", label: "Value", wide: true },
];
const EVENT_COLUMNS = [
  { key: "title", label: "What happened", wide: true },
  { key: "details", label: "More" },
];

const TABLE = { kind: "table", people: [], by: "players" };

/* ── The device copy (IS-047) ────────────────────────────────────────────── */

function readDevice(key) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}
function writeDevice(key, value) {
  try {
    if (value == null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage full or unavailable: the tab still holds the text */
  }
}

/* ── The fields above the text (WK-093 to WK-096) ────────────────────────── */

function KindSelect({ value, onChange, disabled }) {
  return (
    <Select label="Kind" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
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
  );
}

/* ── Someone else saved (IS-049) ─────────────────────────────────────────── */

const listed = (words) => new Intl.ListFormat("en", { type: "conjunction" }).format(words);

/** What a save is refused for; the box it means is marked in its row. */
const ROWS_NEED = "every fact needs a name and a value, and every event a line saying what happened";

/** The keyboard back in the page's text, after the panel it was in has gone. */
const toTheText = () => focusSoon(() => document.querySelector(".ed-pane__ta"));

function ConflictPanel({ conflict, mine, both, onMerge, onTheirs, onMine, onBack }) {
  if (!conflict.current) {
    return (
      <Banner kind="warn" title={conflict.detail} actions={<Button onClick={onBack}>Back to the wiki</Button>}>
        Your text is still here, and on this device, if you want to copy it.
      </Banner>
    );
  }
  return (
    <div className="ed-conflict" role="alert">
      <p className="ed-conflict__msg">
        <b>{conflict.detail}</b> <span>Your changes are safe.</span>
      </p>
      {both.length > 0 && <p>You both changed {listed(both)}. “Keep mine” replaces theirs.</p>}
      <Fold summary="See both versions">
        <div className="ed-conflict__vers">
          <div className="ed-ver">
            <span className="label">Your version</span>
            <pre>{mine}</pre>
          </div>
          <div className="ed-ver ed-ver--theirs">
            <span className="label">The page as it is now</span>
            <pre>{conflict.current.text}</pre>
          </div>
        </div>
      </Fold>
      <div className="row-wrap">
        <Button size="sm" variant="primary" onClick={onMerge}>
          Merge by hand
        </Button>
        <Button size="sm" onClick={onTheirs}>
          Use theirs
        </Button>
        <Button size="sm" onClick={onMine}>
          Keep mine
        </Button>
      </div>
    </div>
  );
}

/* ── The save line (WK-109) ──────────────────────────────────────────────── */

function SaveLine({ state, at, dirty, detail, onRetry }) {
  if (state === "saving") {
    return (
      <p className="save" role="status" aria-live="polite">
        <span className="spin" aria-hidden="true" /> Saving…
      </p>
    );
  }
  if (state === "failed") {
    return (
      <p className="form__err ed-saveline" role="alert">
        <Icon name="warning" />
        <span>
          Not saved{detail ? `: ${detail}` : "."} Your changes are still here, and on this device.{" "}
          {onRetry && (
            <button type="button" className="linkish" onClick={onRetry}>
              Try again
            </button>
          )}
        </span>
      </p>
    );
  }
  return (
    <p className="save" role="status" aria-live="polite">
      <Icon name="good" />{" "}
      {dirty
        ? "Kept on this device as you type"
        : at
          ? `Saved at ${at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZoneName: "short" })}`
          : "Saved"}
    </p>
  );
}

/* ── The page ────────────────────────────────────────────────────────────── */

/** What a rename can make of the old name (#1377), the first being the default. */
const RENAME_CHOICES = [
  ["alias", "Another name for the same thing", (old) => `“${old}” still finds and links to this page.`],
  [
    "former",
    "A name change",
    (old) => `“${old}” becomes a former name. Only GMs see it until a GM says who knows.`,
  ],
  ["none", "Drop the old name", null],
];

export default function Editor() {
  const { id: campaignId, entryId } = useParams();
  const [search] = useSearchParams();
  const navigate = useNavigate();
  // Set when a section's text had to move to the whole page's editor (#1715).
  const yourSection = useLocation().state?.yourSection ?? null;
  const { user } = useAuth();
  const me = user?.id ?? null;
  const { gm: isGm, known: gmKnown, failed: roleFailed, retry: retryRole } = useIsGm(campaignId);
  const roster = useRoster(campaignId, me);
  // The campaign's calendar and its dated lines, for the timeline's "In the world" (#126).
  const world = useWorldContext(campaignId);
  const phone = usePhone();
  const isNew = !entryId;
  const sectionParam = search.get("section");
  const sectionIndex = !isNew && sectionParam != null && /^\d+$/.test(sectionParam) ? Number(sectionParam) : null;

  // Which read the page on screen came from: a change of page, section or
  // person is "loading" until its own read answers — so nothing (the device
  // copy above all) is ever written under the new address from the old
  // page's state.
  const loadKey = `${campaignId}|${entryId ?? "new"}|${sectionIndex ?? ""}|${me ?? ""}`;
  const [entry, setEntry] = useState(null); // the base this edit started from
  const [relationships, setRelationships] = useState([]);
  // Facts a session may have changed (#1280): this page's pending ones, a GM's.
  const [factSugg, setFactSugg] = useState([]);
  const [factWork, setFactWork] = useState(null); // {id, action}
  const [factErr, setFactErr] = useState({}); // {[id]: sentence}
  const [focusRow, setFocusRow] = useState(null); // {row, col}
  const [section, setSection] = useState(null); // {index, title, text, version_id, anchor}
  const [draft, setDraft] = useState(null);
  const [entries, setEntries] = useState([]);
  const [members, setMembers] = useState([]);
  const [owners, setOwners] = useState([]);
  const [templates, setTemplates] = useState(null);
  const [mayCreate, setMayCreate] = useState(undefined); // "edit" | "suggest" | null

  const [saveState, setSaveState] = useState("idle"); // idle | saving | failed | conflict
  const [saveDetail, setSaveDetail] = useState(null);
  const [savedAt, setSavedAt] = useState(null);
  const [conflict, setConflict] = useState(null);
  const [theirs, setTheirs] = useState(null); // "merge by hand": their text, kept beside mine
  const [wholePage, setWholePage] = useState(null); // {title, text}: leaving for the whole page's editor
  const [clash, setClash] = useState(null);
  const [notice, setNotice] = useState(null);
  const [restore, setRestore] = useState(null);
  const [rewriteLinks, setRewriteLinks] = useState(true);
  // #1377: what the old name becomes on a rename.
  const [renameKind, setRenameKind] = useState("alias");
  const [upload, setUpload] = useState(null);
  // "Who can add pictures and files" (#1181). Read on its own so a player who
  // may not add one is not offered the controls the server would refuse.
  const [mediaMode, setMediaMode] = useState("editors");
  useEffect(() => {
    let live = true;
    try {
      Promise.resolve(fetchWikiSettings(campaignId))
        .then((s) => live && setMediaMode(s?.media_add_mode ?? "editors"))
        .catch(() => {});
    } catch {
      /* the default stands: the server asks the question again on every upload */
    }
    return () => {
      live = false;
    };
  }, [campaignId]);
  const [suggested, setSuggested] = useState(false);
  // The id of the page just made. The form is no longer unsaved once it is
  // set, and the move to the new page happens in an effect after that render,
  // so the leave guard never reads a stale "dirty".
  const [createdId, setCreatedId] = useState(null);

  const key = draftKey(campaignId, me, entryId, sectionIndex);

  /* ── Load ──────────────────────────────────────────────────────────────── */

  // The reads, in one: what the editor starts from. Never `asUser` (see the
  // module docstring), and never from the read cache.
  const load = useAsync(async () => {
    const at = loadKey;
    const [list, memberList] = await Promise.all([fetchLoreEntries(campaignId), fetchMembers(campaignId)]);
    if (isNew) {
      const [settings, tpl] = await Promise.all([
        fetchWikiSettings(campaignId),
        fetchWikiTemplates(campaignId).catch(() => []),
      ]);
      return { at, list, memberList, settings, tpl: tpl ?? [] };
    }
    const data = await fetchLoreEntry(campaignId, entryId, { fresh: true });
    const sec =
      sectionIndex != null && data.entry.can_edit ? await fetchLoreSection(campaignId, entryId, sectionIndex) : null;
    return { at, list, memberList, data, sec };
  });
  const { run } = load;
  useEffect(() => {
    run();
  }, [run, loadKey]);

  // What the read answered becomes the editor's state once per answer —
  // adjusted during render (the way `Group.jsx` resets on a new group),
  // not from an effect.
  const [initFor, setInitFor] = useState(null);
  const answer = load.status === "done" && load.result?.at === loadKey ? load.result : null;
  if (answer && initFor !== answer) {
    setInitFor(answer);
    setEntries(answer.list ?? []);
    setMembers(answer.memberList ?? []);
    setSaveState("idle");
    setConflict(null);
    setTheirs(null);
    setWholePage(null);
    setClash(null);
    if (isNew) {
      setMayCreate(answer.settings?.viewer_may_create ?? null);
      setTemplates(answer.tpl);
      const kind = search.get("kind") ?? "npc";
      const start = answer.tpl.find((t) => t.entry_type === kind)?.text ?? "";
      setEntry(null);
      setDraft({
        entryType: kind,
        title: search.get("title") ?? "",
        pronouns: "",
        text: start,
        sidebarFields: [],
        factsDismissed: [],
        factsMeta: null,
        imageCaption: "",
        pictureKind: "pic",
        imageMapId: null,
        timelineEvents: [],
        audience: TABLE,
        fromTemplate: start,
      });
      // A page begun here and never created (#1716).
      const kept = readDevice(key);
      setRestore(kept?.draft ? kept : null);
    } else {
      const e = answer.data.entry;
      const base = { ...draftFrom(e), text: answer.sec ? answer.sec.text : e.text ?? "" };
      setEntry(e);
      setRelationships(answer.data.relationships ?? []);
      setFactSugg(e.fact_suggestions ?? []); // sent to a GM only
      setFactErr({});
      setSection(answer.sec && { ...answer.sec, anchor: sectionAnchor(e.sections, answer.sec.index) });
      setDraft(base);
      setSavedAt(null);
      // The copy left on this device, if it differs from what just loaded.
      const kept = readDevice(key);
      setRestore(kept?.draft && JSON.stringify(kept.draft) !== JSON.stringify(base) ? kept : null);
    }
  }
  const status = load.failed ? "failed" : answer && initFor === answer ? "ready" : "loading";
  const loadError = load.failed ? load.error : null;

  // "Who plays them" is a GM's, on a player's character.
  const ownersApply = !isNew && isGm && entry?.entry_type === "player_character";
  useEffect(() => {
    if (!ownersApply) return undefined;
    const ctrl = new AbortController();
    fetchLoreOwners(campaignId, entryId, { signal: ctrl.signal })
      .then(setOwners)
      .catch(() => {});
    return () => ctrl.abort();
  }, [ownersApply, campaignId, entryId]);

  // The stat block is edited on the sheet (lane 11 PR 13, WIKI-7): a GM's, on an NPC or a creature.
  const statsApply = !isNew && isGm && (entry?.entry_type === "npc" || entry?.entry_type === "creature");

  /* ── What changed ──────────────────────────────────────────────────────── */

  const payload = useMemo(() => {
    if (!draft || isNew || !entry) return null;
    return savePayload({ entry, draft, isGm, section, rewriteLinks, renameKind });
  }, [draft, isNew, entry, isGm, section, rewriteLinks, renameKind]);

  const newDirty =
    isNew &&
    Boolean(draft) &&
    (draft.title.trim() !== (search.get("title") ?? "") ||
      draft.text !== draft.fromTemplate ||
      draft.pronouns.trim() !== "" ||
      rowsOnWire(draft.sidebarFields, ["label", "value"]).length > 0 ||
      rowsOnWire(draft.timelineEvents, ["title", "details"]).length > 0);
  const dirty = isNew ? newDirty && !suggested && !createdId : Boolean(payload) && !wholePage;

  // Kept on the device as it is typed, and dropped once it is saved. A copy
  // still on offer is left alone until the writer has said what to do with it.
  const draftRef = useRef(draft);
  useEffect(() => {
    draftRef.current = draft;
  });
  useEffect(() => {
    if (status !== "ready" || !draft || restore) return undefined;
    if (!dirty) {
      if (!wholePage) writeDevice(key, null);
      return undefined;
    }
    const t = setTimeout(() => {
      writeDevice(key, {
        draft: draftRef.current,
        baseVersionId: section?.version_id ?? entry?.version_id ?? null,
        // What the draft started from, so what was typed can still be told
        // from what wasn't if the page has changed by the time it is put back.
        base: entry && { ...entry, text: undefined },
        textEdited: draftRef.current.text !== ((section ? section.text : entry?.text) ?? ""),
        anchor: section?.anchor ?? null,
        at: Date.now(),
      });
    }, 400);
    return () => clearTimeout(t);
  }, [draft, dirty, status, key, entry, section, restore, wholePage]);

  useLeaveGuard(dirty, entry ? displayTitle(entry) : "this page");
  useEffect(() => {
    if (createdId) navigate(`/campaigns/${campaignId}/wiki/${createdId}`, { replace: true });
  }, [createdId, campaignId, navigate]);
  useEffect(() => {
    if (wholePage) {
      navigate(`/campaigns/${campaignId}/wiki/${entryId}/edit`, { replace: true, state: { yourSection: wholePage } });
    }
  }, [wholePage, campaignId, entryId, navigate]);

  const set = (patch) => setDraft((d) => ({ ...d, ...patch }));

  /* ── Fill it in (#1328): the dice, the bundle and the company ──────────── */

  const valuesOnly = !isNew && entry?.edit_as === "suggest";
  const fill = useFill({ campaignId, draft, setDraft, draftRef, valuesOnly });
  const [company, setCompany] = useState({ skipped: false, result: null, lastBody: null });
  const factSystem = draft?.factsMeta?.system ?? "generic";
  const fillRollable = (row) =>
    Boolean(row._sugg) && !row._known?.value && isRollable(factSystem, draft.entryType, row.label) && !(valuesOnly && isLinkFact(row.label));
  const fillHasDice = Boolean(draft) && anyRollable(factSystem, draft.entryType, { valuesOnly });
  const putCompany = (res) => {
    setDraft((d) => {
      const untouched = !d.text.trim() || d.text === d.fromTemplate || d.text === company.lastBody;
      const text = !res.body ? d.text : untouched ? res.body : `${d.text}\n\n${res.body}`;
      return { ...d, title: res.title, text, sidebarFields: applyCompany(d.sidebarFields, res) };
    });
    setCompany((c) => ({ ...c, result: res, lastBody: res.body ?? null }));
    fill.setSaid(`${res.title}. ${FILL.rolled}`);
  };
  const skipCompany = () => {
    document.querySelector('.ed-fields input[placeholder="What it is called"]')?.focus();
    setCompany((c) => ({ ...c, skipped: true }));
  };

  /* ── Facts a session may have changed (#1280) ──────────────────────────── */

  useEffect(() => {
    if (!focusRow) return;
    const el = document.querySelector(`[data-row="${focusRow.row}"][data-col="${focusRow.col}"]`);
    if (el) el.focus();
    setFocusRow(null);
  }, [focusRow]);

  // A save refused for a blank box takes the writer to it, and the boxes stay
  // marked until they are filled (#1723).
  const [refused, setRefused] = useState(false);
  const blanks = refused && draft ? blankCells(draft.sidebarFields, draft.timelineEvents) : undefined;
  const refuseBlanks = useCallback((d) => {
    const [first] = blankCells(d.sidebarFields, d.timelineEvents);
    setRefused(Boolean(first));
    if (first) setFocusRow(first);
    return Boolean(first);
  }, []);

  // The server writes the fact; this sets that row to what it wrote and moves
  // the base version on, so the next Save does not clash. Everything else
  // typed into the form is kept.
  const writeFactHere = async (s) => {
    if (factWork) return;
    setFactWork({ id: s.id, action: "use" });
    setFactErr((m) => ({ ...m, [s.id]: null }));
    try {
      const res = await applyFactSuggestion(campaignId, s.id);
      const want = s.label.trim().toLowerCase();
      const written = (res?.sidebar_fields ?? []).find((r) => String(r.label ?? "").trim().toLowerCase() === want);
      const draftRows = draftRef.current?.sidebarFields ?? [];
      const hit = draftRows.find((r) => String(r.label ?? "").trim().toLowerCase() === want);
      setEntry((e) => (e ? { ...e, sidebar_fields: res?.sidebar_fields ?? e.sidebar_fields, version_id: res?.version_id ?? e.version_id } : e));
      setSection((sec) => (sec && res?.version_id ? { ...sec, version_id: res.version_id } : sec));
      if (written) {
        setDraft((d) => {
          const has = d.sidebarFields.some((r) => String(r.label ?? "").trim().toLowerCase() === want);
          const rows = has
            ? d.sidebarFields.map((r) =>
                String(r.label ?? "").trim().toLowerCase() === want
                  ? { ...r, value: written.value, audience: written.audience ?? r.audience, _picked: undefined }
                  : r,
              )
            : [...d.sidebarFields, written];
          return { ...d, sidebarFields: rows };
        });
      }
      setFactSugg((list) => list.filter((x) => x.id !== s.id));
      setFocusRow({ row: hit?.id ?? written?.id, col: "value" });
    } catch (err) {
      setFactErr((m) => ({
        ...m,
        [s.id]: `Wayside Table couldn’t write it. The suggestion is still here. Try again.${err?.status && err.status < 500 && err.message ? ` (${err.message})` : ""}`,
      }));
    } finally {
      setFactWork(null);
    }
  };

  const setFactAside = async (s, rowId) => {
    if (factWork) return;
    setFactWork({ id: s.id, action: "dismiss" });
    setFactErr((m) => ({ ...m, [s.id]: null }));
    try {
      await dismissFactSuggestion(campaignId, s.id);
      setFactSugg((list) => list.filter((x) => x.id !== s.id));
      setFocusRow({ row: rowId, col: "value" });
    } catch {
      setFactErr((m) => ({ ...m, [s.id]: "Wayside Table couldn’t set it aside. Try again." }));
    } finally {
      setFactWork(null);
    }
  };

  const factAfter = (row) => {
    const want = String(row.label ?? "").trim().toLowerCase();
    const s = want ? factSugg.find((x) => String(x.label).trim().toLowerCase() === want) : null;
    if (!s) return null;
    const working = factWork?.id === s.id;
    return (
      <li key={`sugg-${s.id}`} className="fsug-pend">
        <div role="group" aria-label={`Suggestion for ${s.label}`} className="fsug-pend__body">
          <div className="fsug-pend__line">
            <span>
              <b>Session {s.session?.number}</b> suggests “{s.value}”
            </span>
            <Button
              size="sm"
              variant="primary"
              aria-label={`Use it: ${s.label} ${s.value}`}
              busy={working && factWork.action === "use"}
              disabled={Boolean(factWork) && !(working && factWork.action === "use")}
              onClick={() => writeFactHere(s)}
            >
              Use it
            </Button>
            <Button
              size="sm"
              variant="ghost"
              aria-label={`Not this one: ${s.label} ${s.value}`}
              busy={working && factWork.action === "dismiss"}
              disabled={Boolean(factWork) && !(working && factWork.action === "dismiss")}
              onClick={() => setFactAside(s, row.id)}
            >
              Not this one
            </Button>
          </div>
          <FactQuote suggestion={s} />
          {factErr[s.id] && <InlineError>{factErr[s.id]}</InlineError>}
        </div>
      </li>
    );
  };

  /* ── The kind's suggested facts (#1279, D320) ──────────────────────────── */

  // `announce`: the writer changed the kind, so say what happened to the rows.
  const [kindNote, setKindNote] = useState(null);
  const applyKindFacts = useCallback(
    async (kind, announce) => {
      let found;
      try {
        found = await fetchSuggestedFacts(campaignId, kind, entryId);
      } catch {
        return; // the facts stay as they are; nothing is lost
      }
      const current = draftRef.current;
      if (!current || current.entryType !== kind) return;
      const gone = new Set((current.factsDismissed ?? []).map((l) => l.trim().toLowerCase()));
      const suggested = (found?.suggested ?? []).filter((x) => !gone.has(x.label.trim().toLowerCase()));
      const { rows } = changeKindFacts(current.sidebarFields, suggested, found?.type_label ?? "");
      setDraft((d) =>
        d.entryType !== kind
          ? d
          : {
              ...d,
              sidebarFields: rows,
              factsMeta: { system: found?.system ?? null, system_label: found?.system_label ?? null, type_label: found?.type_label ?? null },
            },
      );
      if (announce && suggested.length) {
        const kept = filledCount(current.sidebarFields);
        setKindNote(
          `${found.type_label} suggests ${suggested.length} fact${suggested.length === 1 ? "" : "s"}.` +
            (kept ? ` Your ${kept} filled fact${kept === 1 ? "" : "s"} stay${kept === 1 ? "s" : ""}.` : ""),
        );
      } else setKindNote(null);
    },
    [campaignId, entryId],
  );
  // A new page starts with its kind's facts, empty.
  useEffect(() => {
    if (isNew && initFor && draftRef.current) applyKindFacts(draftRef.current.entryType, false);
  }, [isNew, initFor, applyKindFacts]);

  /* ── Save (an existing page) ───────────────────────────────────────────── */

  // One save at a time (#1715): set before the first await, so a second
  // Ctrl+S can't send the same version, or make the same page, again.
  const busyRef = useRef(false);
  const once = async (fn) => {
    if (busyRef.current) return;
    busyRef.current = true;
    try {
      await fn();
    } finally {
      busyRef.current = false;
    }
  };

  /** True unless it failed or has to be asked about. */
  const save = useCallback(
    async (over = {}) => {
      const base = over.entry ?? entry;
      const sec = over.section === undefined ? section : over.section;
      const current = draftRef.current;
      if (!base || !current) return false;
      if (refuseBlanks(current)) {
        setSaveState("failed");
        setSaveDetail(ROWS_NEED);
        return false;
      }
      const body = savePayload({ entry: base, draft: current, isGm, section: sec, rewriteLinks, renameKind });
      if (!body) return true;
      if (over.nameClash) body.name_clash = over.nameClash;
      setSaveState("saving");
      setSaveDetail(null);
      setNotice(null);
      try {
        const res = await updateLoreEntry(campaignId, entryId, body);
        writeDevice(key, null);
        setRestore(null);
        setClash(null);
        setConflict(null);
        setTheirs(null);
        if (res?.suggested) {
          // Where players suggest (IS-054, D233): kept for the GMs, and the
          // page is as it was.
          setSuggested(true);
          setSaveState("idle");
          setDraft(sec ? { ...draftFrom(base), text: sec.text } : draftFrom(base));
          return true;
        }
        // The server answers with the page; with no answer there is nothing to
        // go on from, so keep the editor as it is rather than drafting from
        // nothing (CI caught a draftFrom(undefined) here).
        if (!res) {
          setSaveState("idle");
          setSavedAt(new Date());
          return true;
        }
        setEntry(res);
        // A map chosen as the picture clears the uploaded one (D321).
        if (!sec && body.image_map_id && res.image_url) {
          deleteLoreImage(campaignId, entryId)
            .then(() => setEntry((e) => ({ ...e, image_url: null })))
            .catch(() => {});
        }
        if (sec) {
          const fresh = await fetchLoreSection(campaignId, entryId, sec.index).catch(() => null);
          setSection({
            ...(fresh ?? { ...sec, text: current.text, version_id: res.version_id }),
            anchor: sectionAnchor(res.sections, sec.index) ?? sec.anchor,
          });
          if (fresh && draftRef.current === current) setDraft((d) => ({ ...d, text: fresh.text }));
        } else if (draftRef.current === current) {
          // The server's copy is the one to go on from (its text is
          // normalised); only if nothing was typed while it saved.
          setDraft((d) => ({ ...draftFrom(res), audience: d.audience }));
        }
        setSavedAt(new Date());
        setSaveState("idle");
        if (res.links_rewritten) {
          setNotice(
            `Also changed on ${res.links_rewritten} page${res.links_rewritten === 1 ? "" : "s"} that linked to the old name.`,
          );
        }
        return true;
      } catch (err) {
        if (err?.status === 409 && err.body?.clash) {
          setClash(err.body.clash);
          setSaveState("idle");
          return false;
        }
        if (err?.status === 409) {
          setConflict({ detail: err.body?.detail ?? err.message, current: err.body?.current ?? null });
          setSaveState("conflict");
          return false;
        }
        setSaveState("failed");
        setSaveDetail(err?.status && err.status < 500 ? err.message : null);
        return false;
      }
    },
    [entry, section, isGm, rewriteLinks, renameKind, campaignId, entryId, key, refuseBlanks],
  );

  // A page that also makes pages (#1328): the rolled facts and the new pages
  // in one transaction, then whatever else was typed as an ordinary save.
  const saveWithBundle = async (over = {}) => {
    const current = draftRef.current;
    const base = over.entry ?? entry;
    if (!base || !current) return;
    if (refuseBlanks(current)) {
      setSaveState("failed");
      setSaveDetail(ROWS_NEED);
      return;
    }
    setSaveState("saving");
    setSaveDetail(null);
    try {
      const made = await fill.save({
        only: true,
        page: {
          id: entryId,
          base_version_id: base.version_id,
          entry_type: base.entry_type,
          title: base.title,
          body: base.text ?? "",
        },
      });
      if (made.clashed) {
        setSaveState("idle");
        return;
      }
      if (made?.suggested) {
        setSuggested(true);
        setSaveState("idle");
        return;
      }
      const fresh = made.page;
      const rows = (r) => withSavedFacts(r, fresh.sidebar_fields);
      draftRef.current = { ...draftRef.current, sidebarFields: rows(draftRef.current.sidebarFields) };
      setDraft((d) => ({ ...d, sidebarFields: rows(d.sidebarFields) }));
      setEntry(fresh);
      setConflict(null);
      setTheirs(null);
      // The device copy goes, and it says "Saved", only once the rest is too.
      if (await save({ ...over, entry: fresh })) {
        writeDevice(key, null);
        setSaveState("idle");
        setSavedAt(new Date());
      }
    } catch (err) {
      if (err?.status === 409) {
        setConflict({ detail: err.body?.detail ?? err.message, current: err.body?.current ?? null });
        setSaveState("conflict");
        return;
      }
      setSaveState("failed");
      setSaveDetail(err?.status && err.status < 500 ? err.message : null);
    }
  };
  const saveOrBundle = (over) => once(() => (fill.kept > 0 && !section ? saveWithBundle(over) : save(over)));

  /* ── Someone else saved: she chooses (IS-049) ─────────────────────────── */

  // The draft over the page as it now is: what she never touched is theirs.
  const rebased =
    conflict?.current && draft && !section ? rebaseDraft({ entry, current: conflict.current, draft, isGm }) : null;
  const bothChanged = rebased?.both ?? [];

  /** Takes up the newer version. `{entry, section}` to go on from, or null
   * when her section can't be found on it: the whole page's editor then opens
   * with her text beside it, and nothing is written over. */
  const takeUp = () => {
    const current = conflict.current;
    let sec = null;
    if (section) {
      const index = findSection(current.sections, section.anchor);
      if (index == null) {
        setWholePage({ title: section.title, text: draft.text });
        return null;
      }
      sec = { ...section, index, version_id: current.version_id };
      setSection(sec);
    } else {
      draftRef.current = rebased.draft;
      setDraft(rebased.draft);
    }
    setEntry(current);
    setConflict(null);
    setSaveState("idle");
    return { entry: current, section: sec };
  };
  const mergeByHand = () => {
    const text = conflict.current.text;
    if (takeUp()) setTheirs(text);
    toTheText();
  };
  const useTheirs = async () => {
    const current = conflict.current;
    setConflict(null);
    setSaveState("idle");
    writeDevice(key, null);
    if (section) {
      await run();
      toTheText();
      return;
    }
    setEntry(current);
    setDraft(draftFrom(current));
    toTheText();
  };
  const keepMine = () => {
    // Saved again over the version she has now seen; still merged on the
    // server, never a raw overwrite of what she can't see.
    const from = takeUp();
    toTheText();
    if (from) saveOrBundle(from);
  };

  /* ── Create (a new page) ───────────────────────────────────────────────── */

  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState(null);
  // A new page that also makes pages (#1328): one save, one transaction.
  const createWithBundle = async () => {
    setCreating(true);
    setCreateError(null);
    try {
      // The same fields a hand-made page sends, in the same request: the page
      // is never stored with another audience than the one chosen.
      const page = { id: null, entry_type: draft.entryType, title: draft.title.trim(), body: draft.text };
      if (HAS_PRONOUNS.has(draft.entryType) && draft.pronouns.trim()) page.pronouns = draft.pronouns.trim();
      const events = rowsOnWire(draft.timelineEvents, ["title", "details"]);
      if (events.length) page.timeline_events = events;
      const dismissed = dismissedLabels(draft);
      if (dismissed.length) page.facts_dismissed = dismissed;
      if (isGm && draft.audience && draft.audience.kind !== "table") page.audience = toWire(draft.audience);
      const made = await fill.save({ page });
      if (made.clashed) {
        if (made.page) setCreateError(FILL.clash(made.page.title));
        return;
      }
      if (!restore) writeDevice(key, null);
      if (made?.suggested) {
        setSuggested(true);
        return;
      }
      const fresh = made.page;
      setCreatedId(fresh.id);
    } catch (err) {
      setCreateError(err?.status && err.status < 500 ? err.message : "Wayside Table couldn’t create the page. Nothing you wrote is lost. Try again.");
    } finally {
      setCreating(false);
    }
  };

  const create = async (nameClash = null) => {
    // Already made: this is only waiting for the move to its page.
    if (!draft.title.trim() || createdId) return;
    if (refuseBlanks(draft)) {
      setCreateError(`E${ROWS_NEED.slice(1)}.`);
      return;
    }
    if (fill.kept > 0) return createWithBundle();
    setCreating(true);
    setCreateError(null);
    try {
      const body = {
        entry_type: draft.entryType,
        title: draft.title.trim(),
        pronouns: HAS_PRONOUNS.has(draft.entryType) ? draft.pronouns.trim() || null : null,
        body: draft.text,
        sidebar_fields: rowsOnWire(draft.sidebarFields, ["label", "value"]),
        timeline_events: rowsOnWire(draft.timelineEvents, ["title", "details"]),
      };
      const dismissed = dismissedLabels(draft);
      if (dismissed.length) body.facts_dismissed = dismissed;
      // Who sees a page is a GM's to say (D166); the server refuses it from
      // anyone else.
      if (isGm && draft.audience && draft.audience.kind !== "table") body.audience = toWire(draft.audience);
      if (nameClash) body.name_clash = nameClash;
      const created = await createLoreEntry(campaignId, body);
      // The page made may not be the one still on offer.
      if (!restore) writeDevice(key, null);
      if (created?.suggested) {
        setSuggested(true);
        return;
      }
      setCreatedId(created.id);
    } catch (err) {
      if (err?.status === 409 && err.body?.clash) setClash(err.body.clash);
      else setCreateError(err?.status && err.status < 500 ? err.message : "Wayside Table couldn’t create the page. Nothing you wrote is lost. Try again.");
    } finally {
      setCreating(false);
    }
  };

  const chooseNames = () => {
    const choice = { title: clash.suggested_title, other_title: clash.suggested_other_title ?? null };
    setClash(null);
    if (isNew) once(() => create(choice));
    else once(() => save({ nameClash: choice }));
  };

  /* ── Render ────────────────────────────────────────────────────────────── */

  const backTo = isNew ? `/campaigns/${campaignId}/wiki` : `/campaigns/${campaignId}/wiki/${entryId}`;
  const back = (label) => (
    <div className="leafbar">
      <Link className="btn btn--ghost btn--sm leafbar__back" to={backTo}>
        <Icon name="back" /> {label}
      </Link>
    </div>
  );

  if (status === "loading" || (status !== "failed" && !gmKnown && !roleFailed)) {
    return (
      <Doc className="qb qb-wiki ed" before={back(WIKI)} label={WIKI}>
        <Busy>{isNew ? "Opening a new page…" : "Opening the editor…"}</Busy>
      </Doc>
    );
  }

  if (status === "failed" || !gmKnown) {
    if (loadError?.status === 403) {
      return (
        <Doc className="qb qb-wiki ed" before={back(WIKI)} label={WIKI} title="This page isn’t shared with you">
          <p className="muted">You don’t have a way to see this page.</p>
        </Doc>
      );
    }
    if (loadError?.status === 404) {
      return (
        <Doc className="qb qb-wiki ed" before={back(WIKI)} label={WIKI} title="This page isn’t here">
          <p className="muted">It may have been deleted, or the section is no longer on the page.</p>
        </Doc>
      );
    }
    return (
      <Doc className="qb qb-wiki ed" before={back(WIKI)} label={WIKI} title={isNew ? "A new page" : undefined}>
        <Banner
          kind="warn"
          title={isNew ? "The new page didn’t open" : "The editor didn’t open"}
          actions={
            <Button
              onClick={() => {
                if (roleFailed) retryRole();
                if (status === "failed") load.retry();
              }}
            >
              Try again
            </Button>
          }
        >
          {isNew ? "Something went wrong on our side. Nothing has been created." : "Nothing about the page has changed."}
        </Banner>
      </Doc>
    );
  }

  /* A new page nobody here may start (WK-134) */
  if (isNew && mayCreate === null) {
    return (
      <Doc className="qb qb-wiki ed" before={back(WIKI)} label={WIKI} title="New pages are the GM’s to write">
        <p className="muted">
          In this campaign the GM writes the wiki. You can still write on your own character’s page, and suggest changes
          in its Talk tab.
        </p>
        <div className="row-wrap">
          <Link className="btn btn--primary" to={`/campaigns/${campaignId}/wiki`}>
            Back to the wiki
          </Link>
        </div>
      </Doc>
    );
  }

  /* An existing page this reader may not edit (WK-092) */
  if (!isNew && !entry.can_edit && entry.edit_as !== "suggest") {
    return (
      <Doc className="qb qb-wiki ed" before={back(displayTitle(entry))} label={WIKI} title="You can read this page, not change it">
        <p className="muted">
          Who may change a page is set in the wiki’s settings. Ask a GM, or say what should change in
          the page’s Talk tab.
        </p>
        <div className="row-wrap">
          <Link className="btn btn--primary" to={backTo}>
            Back to {displayTitle(entry)}
          </Link>
        </div>
      </Doc>
    );
  }

  if (suggested) {
    return (
      <Doc className="qb qb-wiki ed" before={back(isNew ? WIKI : displayTitle(entry))} label={WIKI} title="Sent to the GM">
        <p className="muted">
          It waits in Suggested wiki updates until a GM accepts it. What you wrote is kept with it.
        </p>
        <div className="row-wrap">
          <Link className="btn btn--primary" to={backTo}>
            {isNew ? "Back to the wiki" : `Back to ${displayTitle(entry)}`}
          </Link>
        </div>
      </Doc>
    );
  }

  const suggestOnly = isNew ? mayCreate === "suggest" : entry.edit_as === "suggest";
  const mayAddPictures = isGm || mediaMode !== "gm_only";
  // A suggestion carries no fetch (it is a suggestion, not an edit), and a page
  // not yet made has nowhere to keep the picture.
  const canBringIn = mayAddPictures && !suggestOnly && !isNew && Boolean(entryId);
  const title = isNew ? draft.title.trim() || "A new page" : displayTitle(entry);
  const pageAudience = draft.audience ?? TABLE;
  // A player reads an unidentified item under the party's name; renaming it
  // from there would rename the real one (IS-122), so the name is a GM's.
  const nameLocked = !isNew && !isGm && entry.unidentified;
  const kindChanged = !isNew && draft.entryType !== entry.entry_type;

  const resolveLink = (t) => {
    const k = t.trim().toLowerCase();
    const hit = entries.find(
      (e) => e.title.toLowerCase() === k || (e.aliases ?? []).some((a) => a.alias.toLowerCase() === k),
    );
    return hit
      ? { kind: "page", href: `/campaigns/${campaignId}/wiki/${hit.id}` }
      : { kind: "wanted", title: t };
  };
  const wantedHref = (t) => `/campaigns/${campaignId}/wiki/new?title=${encodeURIComponent(t)}`;

  const sectionBadge = section ? (
    <>
      <span className="ed-badge">
        Editing 1 section · <b>{section.title || "The opening"}</b>
      </span>
      <span className="faint">The rest of the page stays as it is.</span>{" "}
      <Link className="linkish" to={`/campaigns/${campaignId}/wiki/${entryId}/edit`}>
        The whole page
      </Link>
    </>
  ) : !isNew && (entry.sections ?? []).length > 1 ? (
    <label className="ed-sectionpick">
      <span className="faint">1 section</span>{" "}
      <select
        className="field"
        value=""
        disabled={dirty}
        title={dirty ? "Save first, then pick a section" : undefined}
        onChange={(e) => e.target.value && navigate(`?section=${e.target.value}`)}
      >
        <option value="">The whole page</option>
        {entry.sections.map((s) => (
          <option key={s.index} value={s.index}>
            {s.title || "The opening"}
          </option>
        ))}
      </select>
    </label>
  ) : null;

  return (
    <Doc
      className="qb qb-wiki ed"
      before={back(isNew ? WIKI : displayTitle(entry))}
      label={isNew ? `${WIKI} · A new page` : `${WIKI} · Editing`}
      title={title}
    >
      {restore && (
        <Banner
          kind="info"
          title={isNew ? "You have an unfinished new page on this device" : "You have changes to this page on this device"}
          actions={
            <>
              <Button
                size="sm"
                onClick={() => {
                  setDraft(restore.draft);
                  // A section may have moved since: find hers again.
                  const index = section && restore.anchor ? findSection(entry.sections, restore.anchor) : section?.index;
                  if (section && index == null) {
                    setWholePage({ title: restore.anchor.title, text: restore.draft.text });
                    return;
                  }
                  // Made against an older copy: the save then says so (409),
                  // rather than going over whatever changed since.
                  const current = section?.version_id ?? entry?.version_id;
                  const stale = restore.baseVersionId && current && restore.baseVersionId !== current;
                  if (section) {
                    setSection({
                      ...section,
                      index,
                      anchor: restore.anchor ?? section.anchor,
                      version_id: stale ? restore.baseVersionId : section.version_id,
                    });
                  } else if (stale) {
                    setEntry({
                      ...entry,
                      ...restore.base,
                      text: restore.textEdited === false ? restore.draft.text : entry.text,
                      version_id: restore.baseVersionId,
                    });
                  }
                  setRestore(null);
                }}
              >
                {isNew ? "Put it back" : "Put them back"}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  writeDevice(key, null);
                  setRestore(null);
                }}
              >
                {isNew ? "Throw it away" : "Throw them away"}
              </Button>
            </>
          }
        >
          {!isNew
            ? "They never reached the server."
            : restore.draft.title?.trim()
              ? `“${restore.draft.title.trim()}” was never created.`
              : "It has no name yet, and it was never created."}
        </Banner>
      )}

      {suggestOnly && (
        <Banner kind="info" title="A GM decides whether it goes in">
          In this campaign players suggest. Yours goes to Suggested wiki updates, and nothing changes until a GM accepts it.
        </Banner>
      )}

      {conflict && (
        <ConflictPanel
          conflict={conflict}
          mine={draft.text}
          both={bothChanged}
          onMerge={mergeByHand}
          onTheirs={useTheirs}
          onMine={keepMine}
          onBack={() => navigate(`/campaigns/${campaignId}/wiki`)}
        />
      )}

      {clash && (
        <Banner
          kind="warn"
          title={`There is already a page called ${clash.title}`}
          actions={
            <>
              <Button size="sm" variant="primary" onClick={chooseNames}>
                Call them that
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setClash(null)}>
                Change the name
              </Button>
            </>
          }
        >
          This one will be <b>{clash.suggested_title}</b>
          {clash.suggested_other_title ? (
            <>
              , the other page becomes <b>{clash.suggested_other_title}</b>, and <b>{clash.title.replace(/\s*\([^)]*\)$/, "")}</b>{" "}
              itself will list both.
            </>
          ) : (
            <>. The other page isn’t yours to rename, so it keeps its name.</>
          )}{" "}
          <Link className="linkish" to={`/campaigns/${campaignId}/wiki/${clash.id}`}>
            Open the other page
          </Link>
        </Banner>
      )}

      <div role="status">{notice && <p className="faint ed-notice">{notice}</p>}</div>

      {!section && (
        <div className="ed-fields">
          <KindSelect value={draft.entryType} disabled={!isNew && !isGm} onChange={(v) => {
            // WK-137: changing the kind keeps what was written; a new page
            // still holding only the old kind's template takes the new one's.
            const tpl = (templates ?? []).find((t) => t.entry_type === v)?.text;
            if (isNew && tpl != null && draft.text === draft.fromTemplate) set({ entryType: v, text: tpl, fromTemplate: tpl });
            else set({ entryType: v });
            draftRef.current = { ...draftRef.current, entryType: v };
            applyKindFacts(v, true);
          }} />
          <Field
            label="Name"
            value={draft.title}
            required
            disabled={nameLocked}
            hint={nameLocked ? "The party’s name for it. Only a GM can rename it." : undefined}
            placeholder="What it is called"
            onChange={(e) => set({ title: e.target.value })}
          />
          {HAS_PRONOUNS.has(draft.entryType) && (
            <PronounField value={draft.pronouns} onChange={(pronouns) => set({ pronouns })} />
          )}
          {isGm && (
            <div className="form__row ed-fields__aud">
              <span className="form__lab">Who sees this page</span>
              <AudienceControl
                value={pageAudience}
                onChange={(a) => set({ audience: a, audienceChanged: true })}
                roster={roster}
                gm
                use="article"
                options={["table", "party", "chosen", "gm"]}
                label="Who sees this page"
              />
            </div>
          )}
          {kindChanged && (
            <p className="faint ed-fields__wide">
              Changed from {ENTRY_TYPE_LABELS[entry.entry_type]} to {ENTRY_TYPE_LABELS[draft.entryType]}: what you wrote
              stays.
            </p>
          )}
          {!isNew && draft.title.trim() !== entry.title && draft.title.trim() && (
            <>
              <fieldset className="ed-fields__wide ed-renamekind">
                <legend>What happens to “{entry.title}”</legend>
                {RENAME_CHOICES.map(([value, label, hint]) => (
                  <label key={value} className="ed-renamekind__opt">
                    <input
                      type="radio"
                      name="ed-rename-kind"
                      value={value}
                      checked={renameKind === value}
                      onChange={() => setRenameKind(value)}
                    />
                    <span>
                      {label}
                      {hint && <span className="faint ed-renamekind__hint">{hint(entry.title)}</span>}
                    </span>
                  </label>
                ))}
              </fieldset>
              <label className="ed-fields__wide ed-rename">
                <input type="checkbox" checked={rewriteLinks} onChange={(e) => setRewriteLinks(e.target.checked)} /> Also
                change it on the pages that link here.
              </label>
            </>
          )}
        </div>
      )}

      {isNew && draft.fromTemplate && draft.text === draft.fromTemplate && (
        <p className="faint ed-from">Started from the {ENTRY_TYPE_LABELS[draft.entryType] ?? "page"} template.</p>
      )}

      {isNew && !section && draft.entryType === "business" && !company.skipped && (
        <FillCompany
          campaignId={campaignId}
          system={factSystem}
          result={company.result}
          onRolled={putCompany}
          onSkip={skipCompany}
        />
      )}

      <EditorPane
        value={draft.text}
        onChange={(text) => set({ text })}
        campaignId={campaignId}
        entryId={entryId}
        entries={entries}
        roster={roster}
        isGm={isGm}
        phone={phone}
        heading={
          <>
            <span className="label">{isNew ? "Writing" : "Editing"}</span> <b>{title}</b>
          </>
        }
        badge={sectionBadge}
        resolveLink={resolveLink}
        wantedHref={wantedHref}
        onSave={() => (isNew ? once(() => create()) : saveState !== "conflict" && saveOrBundle())}
        onUploadState={setUpload}
        mayAddPictures={mayAddPictures}
        canBringIn={canBringIn}
      />

      {upload && (
        <p className={upload.state === "failed" ? "form__err ed-upload" : "faint ed-upload"} role="status">
          {upload.state === "uploading" ? (
            <>
              <span className="spin" aria-hidden="true" /> Uploading {upload.name}…
            </>
          ) : (
            <>
              <Icon name="warning" /> The picture didn’t upload. {upload.message}
            </>
          )}
        </p>
      )}

      {theirs != null && (
        <Fold summary="The page as it is now, to copy from" open>
          <pre className="ed-theirs">{theirs}</pre>
        </Fold>
      )}

      {yourSection && !section && (
        <Fold summary={`What you wrote in “${yourSection.title || "The opening"}”, to copy in`} open>
          <p className="faint">That section has moved or changed, so nothing was saved over it.</p>
          <pre className="ed-theirs">{yourSection.text}</pre>
        </Fold>
      )}

      {!section && (
        <>
          <RowsEditor
            title="The facts"
            noun="fact"
            empty="No facts yet. A fact is a line in the margin: where it is, who runs it, what it costs."
            rows={draft.sidebarFields}
            onChange={(rows) =>
              setDraft((d) => ({
                ...d,
                sidebarFields: settleTyped(d.sidebarFields, rows),
                factsDismissed: afterRowsChange(d.sidebarFields, rows, d.factsDismissed),
              }))
            }
            headActs={fillHasDice ? <RollRest busy={fill.busy === "rest"} onClick={fill.rollRest} /> : undefined}
            dice={
              fillHasDice
                ? (row) => (
                    <RowDice row={row} rollable={fillRollable(row)} busy={fill.busy !== null} onRoll={fill.roll} />
                  )
                : undefined
            }
            valueNote={fillHasDice ? (row) => <RolledMark row={row} /> : undefined}
            sub={
              draft.factsMeta?.type_label
                ? `Suggested for ${withArticle(draft.factsMeta.type_label)}${draft.factsMeta.system_label && draft.factsMeta.system !== "generic" ? ` in ${draft.factsMeta.system_label}` : ""}`
                : undefined
            }
            note={kindNote}
            quiet="Empty facts aren’t shown."
            after={
              fillHasDice || factSugg.length
                ? (row) => (
                    <>
                      {fillHasDice && !valuesOnly && (
                        <LinkChoice
                          row={row}
                          busy={fill.busy !== null}
                          onNew={fill.useNew}
                          onAgain={fill.roll}
                          onPick={fill.pickExisting}
                        />
                      )}
                      {factSugg.length ? factAfter(row) : null}
                    </>
                  )
                : undefined
            }
            columns={FACT_COLUMNS}
            blanks={blanks}
            roster={roster}
            isGm={isGm}
          />
          <p className="sr-only" role="status">
            {fill.said}
          </p>
          {fill.error && <InlineError>{fill.error}</InlineError>}
          <Bundle
            items={fill.bundle}
            busy={fill.busy !== null}
            onKeep={fill.keep}
            onDrop={fill.drop}
            onAgain={fill.rollAgain}
            onUse={fill.useTheOneYouHave}
            onDiscard={fill.discard}
          />
          <RowsEditor
            title="Timeline"
            noun="event"
            empty="Nothing on this page’s timeline yet."
            rows={draft.timelineEvents}
            onChange={(rows) => set({ timelineEvents: rows })}
            columns={EVENT_COLUMNS}
            blanks={blanks}
            roster={roster}
            isGm={isGm}
            extra={(row, update, mark) => (
              <WorldCell
                row={row}
                rows={draft.timelineEvents}
                onChange={update}
                context={world}
                entryId={entryId}
                isGm={isGm}
                campaignId={campaignId}
                mark={mark}
              />
            )}
          />
          <LinkSuggestions text={draft.text} entries={entries} entryId={entryId} onChange={(text) => set({ text })} />
        </>
      )}

      {!isNew && !section && (
        <>
          {/* The stat block is edited on the sheet (lane 11 PR 13): open it, or make one. */}
          {statsApply && (
            <Section title="Stat block">
              {entry.sheet ? (
                <Link className="btn btn--sm" to={`/campaigns/${campaignId}/wiki/${entryId}/sheet`}>
                  {OPEN_THE_SHEET}
                </Link>
              ) : (
                <MakeSheetButton
                  campaignId={campaignId}
                  entryId={entryId}
                  size="sm"
                  onMade={() => navigate(`/campaigns/${campaignId}/wiki/${entryId}/sheet`)}
                />
              )}
            </Section>
          )}
          {entry.can_edit && (
            <PagePicture
              campaignId={campaignId}
              entry={entry}
              isGm={isGm}
              mayAdd={mayAddPictures}
              onChanged={(url) => setEntry((e) => ({ ...e, image_url: url }))}
              picture={{ kind: draft.pictureKind, mapId: draft.imageMapId, caption: draft.imageCaption }}
              onPicture={(patch) =>
                set({
                  ...("kind" in patch ? { pictureKind: patch.kind } : {}),
                  ...("mapId" in patch ? { imageMapId: patch.mapId } : {}),
                  ...("caption" in patch ? { imageCaption: patch.caption } : {}),
                })
              }
            />
          )}
          {entry.can_edit_relationships && (
            <RelationshipManager
              campaignId={campaignId}
              entryId={entryId}
              relationships={relationships}
              entries={entries}
              onChanged={() =>
                fetchLoreEntry(campaignId, entryId, { fresh: true })
                  .then((d) => setRelationships(d.relationships ?? []))
                  .catch(() => {})
              }
            />
          )}
          {ownersApply && (
            <OwnerManager campaignId={campaignId} entryId={entryId} members={members} owners={owners} onSaved={setOwners} />
          )}
        </>
      )}

      {/* The save row: one Save for the text, the fields, the facts and the
          timeline (lane 6c's one Save). It is the document's last child, and
          sticky, so it stays at the window's bottom for every section above it
          and settles at the end of the page, clear of the footer (#1023): a
          `position: sticky; bottom: 0` row only holds while its natural place
          is still below the window, and mid-page that was lost the moment the
          reader scrolled past it. The stat block, picture, relationships and
          owners each save themselves, on their own buttons. */}
      <div className="ed-actions">
        {isNew ? (
          <>
            {createError && (
              <p className="form__err" role="alert">
                <Icon name="warning" /> {createError}
              </p>
            )}
            <Button variant="primary" busy={creating} disabled={!draft.title.trim() || creating} onClick={() => once(() => create())}>
              {creating ? "Creating…" : fill.kept > 0 ? FILL.saveMake(fill.kept) : suggestOnly ? "Suggest this page" : "Create the page"}
            </Button>
            <Link className="btn btn--ghost" to={backTo}>
              Cancel
            </Link>
          </>
        ) : (
          <>
            <SaveLine
              state={saveState === "conflict" ? "idle" : saveState}
              at={savedAt}
              dirty={dirty}
              detail={saveDetail}
              onRetry={dirty ? () => saveOrBundle() : null}
            />
            <Button
              variant="primary"
              busy={saveState === "saving"}
              disabled={!dirty || saveState === "saving" || saveState === "conflict"}
              onClick={() => saveOrBundle()}
            >
              {fill.kept > 0 ? FILL.saveMake(fill.kept) : suggestOnly ? "Suggest it" : "Save"}
            </Button>
            <Link className="btn btn--ghost" to={backTo}>
              {dirty ? "Cancel" : "Close editor"}
            </Link>
          </>
        )}
      </div>
    </Doc>
  );
}
