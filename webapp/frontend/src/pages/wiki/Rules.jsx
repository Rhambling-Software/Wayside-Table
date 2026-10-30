/**
 * Rules & bestiary (WIKI-15, lane 8 page P6, #734; the drawing's `rules`,
 * 6d:677-710). "The largest pipe with no tap": the game system's content
 * packs, searched from a chapter of the wiki (IS-067, IS-171), every hit
 * tagged as rules so it never passes for the story.
 *
 *   - A rule opens with its source cited (IS-176); a creature as a stat block
 *     (IS-175). Both from `GET /reference/{id}` (API-009).
 *   - "Make it ours" (IS-068, GM only): a new page that keeps a link back to
 *     its rules entry — lane 8 PR 5's `POST /reference/{id}/make-ours`.
 *   - "Add to a sheet ▾" (IS-433, lane 11 PR 14): onto a character or block
 *     the reader may edit (`AddToSheet.jsx`); no menu when there is none.
 *   - House rules are ordinary pages (IS-069), in Lore.
 *   - The licence line at the foot (IS-178, IS-392, D64): each loaded pack's
 *     licence and the notice it requires, shown to members here and on no
 *     public page.
 *   - No rules loaded: where a GM loads a pack.
 *
 * Browse (#1240, lane6e.html): with the box empty, the kinds with counts; a
 * kind opens as an A to Z list, a numbered page at a time, with level, pack and
 * in-kind search filters. All of it is in the URL (kind, page, lvlmin, lvlmax,
 * pack, q). Typing with no kind open searches everything, as before.
 *
 * No new server: the search and the read are API-008 and API-009. "Ask the
 * rules" (IS-189) is deferred and not drawn.
 */

import { useEffect, useId, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Doc,
  Field,
  Icon,
  InlineError,
  KV,
  Label,
  Modal,
  Pager,
  Section,
} from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { fetchCampaign } from "../../api/campaigns.js";
import { fetchReferenceEntry, fetchRuleKinds, fetchRulesPage, listPacks } from "../../api/contentPacks.js";
import { makeRuleOurs, searchRules } from "../../api/handouts.js";
import { CONTENT_PACKS, RULES_AND_BESTIARY } from "../../vocabulary.js";
import { AddToSheet } from "./AddToSheet.jsx";
import "./Rules.css";

const DEBOUNCE_MS = 250;

/** "Creature 2", "Condition", "Skill action". */
function kindWord(r) {
  const k = String(r.kind ?? "").replace(/_/g, " ");
  const word = k ? k[0].toUpperCase() + k.slice(1) : "Rule";
  return r.level != null ? `${word} ${r.level}` : word;
}

const fmt = (n) => Number(n).toLocaleString("en-GB");

/** "A", "A and B", "A, B and C". */
const listNames = (names) =>
  names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;

/** A whole number from the URL, or null. */
const intParam = (v) => {
  const n = parseInt(v ?? "", 10);
  return Number.isFinite(n) ? n : null;
};

/** The empty-list sentence for a kind: the level filter first, else the search. */
function noneSentence(lower, lvlMin, lvlMax, q) {
  if (lvlMin != null && lvlMax != null)
    return lvlMin === lvlMax ? `No ${lower} at level ${lvlMin}.` : `No ${lower} between level ${lvlMin} and ${lvlMax}.`;
  if (lvlMin != null) return `No ${lower} at level ${lvlMin} or higher.`;
  if (lvlMax != null) return `No ${lower} at level ${lvlMax} or lower.`;
  if (q) return `No ${lower} match “${q}”.`;
  return `No ${lower}.`;
}

/** The packs this campaign's rules come from: the instance's for its game
 *  system, and its own. Active ones only — a disabled pack is out of every
 *  search, so its licence line would be about nothing on the page. */
async function loadPacks(campaignId, systemKey) {
  const [instance, own] = await Promise.all([
    listPacks({ scope: "instance" }).catch(() => []),
    listPacks({ scope: "campaign", campaignId }).catch(() => []),
  ]);
  return [...(instance ?? []), ...(own ?? [])].filter((p) => p.status === "active" && p.system_key === systemKey);
}

/* ── One entry, open ──────────────────────────────────────────────────── */

function statValue(v) {
  if (Array.isArray(v)) return v.join(", ");
  if (v && typeof v === "object") return Object.entries(v).map(([k, x]) => `${k} ${x}`).join(", ");
  return String(v);
}

const humanKey = (key) => {
  const s = String(key).replace(/_/g, " ");
  return s.length <= 3 ? s.toUpperCase() : s[0].toUpperCase() + s.slice(1);
};

function sourceLine(entry) {
  const ref = entry.source_ref ?? {};
  const book = ref.book || ref.title || ref.source || null;
  const page = ref.page != null ? `p. ${ref.page}` : null;
  return [book, page, entry.source?.pack_name].filter(Boolean).join(" · ");
}

function EntryOpen({ campaignId, hit, gm, onMakeOurs }) {
  const [state, setState] = useState({ id: null, entry: null, failed: false });
  useEffect(() => {
    const ctrl = new AbortController();
    fetchReferenceEntry(hit.id, { campaignId, signal: ctrl.signal })
      .then((entry) => setState({ id: hit.id, entry, failed: false }))
      .catch((err) => {
        if (err?.name !== "AbortError") setState({ id: hit.id, entry: null, failed: true });
      });
    return () => ctrl.abort();
  }, [campaignId, hit.id]);

  if (state.id !== hit.id) return <Busy>Opening it…</Busy>;
  if (state.failed) return <p className="muted">It did not open. Close it and try again.</p>;
  const e = state.entry;
  // A stat envelope, `{system, schema_version, values}` (reference/adapters).
  const values = e.stats && typeof e.stats.values === "object" ? e.stats.values : null;
  const stats = values ? Object.entries(values).filter(([, v]) => v != null && v !== "") : [];
  const creature = e.kind === "creature" && stats.length > 0;
  const paragraphs = String(e.body_md || e.summary || "")
    .split(/\n{2,}/)
    .map((p) => p.trim())
    .filter(Boolean);
  return (
    <div className={creature ? "rule-open rule-open--creature" : "rule-open"}>
      {creature ? (
        <div className="statblock">
          <div className="statblock__head">
            <b>{e.name}</b>
            <span>{kindWord(e)}</span>
          </div>
          {e.traits?.length > 0 && (
            <div className="statblock__traits">
              {e.traits.map((t) => (
                <span key={t} className="statblock__trait">
                  {t}
                </span>
              ))}
            </div>
          )}
          <KV rows={stats.map(([k, v]) => [humanKey(k), statValue(v)])} />
        </div>
      ) : null}
      {paragraphs.map((p, i) => (
        <p key={i}>{p}</p>
      ))}
      <p className="faint rule-open__src">{sourceLine(e)}</p>
      <div className="rule-open__acts">
        <AddToSheet campaignId={campaignId} entry={e} />
        {gm && (
          <Button size="sm" onClick={() => onMakeOurs(e)}>
            Make it ours
          </Button>
        )}
      </div>
    </div>
  );
}

/* ── One hit, a row: the search's and a kind's list alike ─────────────── */

function Hit({ r, open, onToggle, campaignId, gm, onMakeOurs, gmLabel = "GM only" }) {
  return (
    <li className="rules__hit">
      <div className="rules__top">
        <button
          type="button"
          className="linkish rules__name"
          aria-expanded={open}
          onClick={() => onToggle(open ? null : r.id)}
        >
          {r.name}
        </button>
        <Chip kind="on">Rules</Chip>
        <Chip>{kindWord(r)}</Chip>
        {r.visibility === "gm" && <Chip kind="gm">{gmLabel}</Chip>}
      </div>
      {r.summary && <p className="rules__sum">{r.summary}</p>}
      <p className="faint rules__src">{r.source?.pack_name}</p>
      {open && <EntryOpen campaignId={campaignId} hit={r} gm={gm} onMakeOurs={onMakeOurs} />}
    </li>
  );
}

/* ── Browse: the kinds, with nothing typed ────────────────────────────── */

function KindsGrid({ kinds, gm, onRetry, onOpen }) {
  if (kinds.status === "busy") return <Busy>Loading the kinds…</Busy>;
  if (kinds.status === "failed") return <InlineError onRetry={onRetry}>The kinds did not load.</InlineError>;
  const { kinds: list = [], packs = [], gm_only_total: gmOnly = 0 } = kinds.data ?? {};
  if (!list.length) return null;
  return (
    <>
      <div className="rkhead">
        <h2>Browse</h2>
        {packs.length > 0 && <span className="faint">{listNames(packs.map((p) => p.name))}</span>}
      </div>
      <ul className="rk">
        {list.map((k) => (
          <li key={k.kind}>
            <button type="button" className="rk__b" onClick={() => onOpen(k.kind)}>
              <b>{k.label}</b>
              <span className="rk__n">{fmt(k.count)}</span>
            </button>
          </li>
        ))}
      </ul>
      {gm && gmOnly > 0 && (
        <p className="rk__note">
          Counts include {fmt(gmOnly)} {gmOnly === 1 ? "entry" : "entries"} only GMs see.
        </p>
      )}
    </>
  );
}

/* ── Browse: a kind, opened ───────────────────────────────────────────── */

/** The server's level range as whole numbers for the selects, or null when
    the kind has no levels (it answers `{min: null, max: null}`). A 5e
    challenge rating of ⅛ is offered as 0. */
function wholeRange(r) {
  if (!r || r.min == null || r.max == null) return null;
  return { min: Math.floor(r.min), max: Math.ceil(r.max) };
}

function LevelSelect({ label, value, range, onChange }) {
  const id = useId();
  const nums = [];
  if (range) for (let n = range.min; n <= range.max; n++) nums.push(n);
  if (value != null && !nums.includes(value)) nums.push(value);
  nums.sort((a, b) => a - b);
  return (
    <>
      <label className="sr-only" htmlFor={id}>
        {label}
      </label>
      <select className="field" id={id} value={value ?? ""} onChange={(e) => onChange(intParam(e.target.value))}>
        <option value="">Any</option>
        {nums.map((n) => (
          <option key={n} value={n}>
            {n}
          </option>
        ))}
      </select>
    </>
  );
}

function KindOpen({
  kind,
  kindInfo,
  packs,
  filters,
  range,
  qInput,
  onQInput,
  onFilter,
  onPage,
  answer,
  answered,
  onRetry,
  open,
  onToggle,
  campaignId,
  gm,
  onMakeOurs,
  headingRef,
}) {
  const searchId = useId();
  const raw = kindInfo?.label ?? String(kind).replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
  const lower = raw.toLowerCase();
  const { lvlMin, lvlMax, packId, q } = filters;
  const data = answered && !answer.failed ? answer.data : null;
  const pages = data ? Math.max(1, Math.ceil(data.total / (data.per_page || 50))) : 1;
  const hasLevel = lvlMin != null || lvlMax != null;

  let body;
  if (!answered) body = <Busy>Loading {lower}…</Busy>;
  else if (answer.failed)
    body = (
      <InlineError onRetry={onRetry}>The {lower} didn’t load. Your filters are kept.</InlineError>
    );
  else if (!data.items.length)
    body = (
      <p className="rules__none" role="status">
        {noneSentence(lower, lvlMin, lvlMax, q)}{" "}
        {hasLevel && (
          <Button variant="ghost" size="sm" onClick={() => onFilter({ lvlmin: null, lvlmax: null })}>
            Clear the level
          </Button>
        )}
      </p>
    );
  else
    body = (
      <>
        <ul className="rules__hits">
          {data.items.map((r) => (
            <Hit
              key={r.id}
              r={r}
              open={open === r.id}
              onToggle={onToggle}
              campaignId={campaignId}
              gm={gm}
              onMakeOurs={onMakeOurs}
              gmLabel="GMs only"
            />
          ))}
        </ul>
        {data.capped && (
          <p className="rlmore" role="status">
            The search shows the best 500. Narrow it with a level, a pack or a word.
          </p>
        )}
        {pages > 1 && (
          <div className="rlmore rlmore--pages">
            <span>
              Page {data.page} of {pages}
            </span>
            <Pager page={data.page} pages={pages} onPage={onPage} />
          </div>
        )}
      </>
    );

  return (
    <>
      <p className="rk__back">
        <Link className="textlink" to={{ search: "" }}>
          ‹ All kinds
        </Link>
      </p>
      <div className="rkhead">
        <h2 ref={headingRef} tabIndex={-1}>
          {raw}
        </h2>
        {data && <span className="rk__n">{fmt(data.total)}</span>}
      </div>
      <div className="rkf" role="group" aria-label={`Filter ${lower}`}>
        {(range || hasLevel) && (
          <div className="form__row">
            <span className="label">Level</span>
            <div className="rkf__lvl">
              <LevelSelect label="Lowest level" value={lvlMin} range={range} onChange={(v) => onFilter({ lvlmin: v, ...(v != null && lvlMax != null && v > lvlMax ? { lvlmax: v } : {}) })} />
              <span>to</span>
              <LevelSelect label="Highest level" value={lvlMax} range={range} onChange={(v) => onFilter({ lvlmax: v, ...(v != null && lvlMin != null && v < lvlMin ? { lvlmin: v } : {}) })} />
            </div>
          </div>
        )}
        {packs.length > 1 && (
          <div className="form__row">
            <span className="label">Pack</span>
            <div className="rkf__packs" role="group" aria-label="Pack">
              <Button size="sm" aria-pressed={!packId} onClick={() => onFilter({ pack: null })}>
                All packs
              </Button>
              {packs.map((p) => (
                <Button key={p.id} size="sm" aria-pressed={packId === p.id} onClick={() => onFilter({ pack: p.id })}>
                  {p.name}
                </Button>
              ))}
            </div>
          </div>
        )}
        <Field
          className="rkf__q"
          id={searchId}
          type="search"
          label={
            <>
              <Icon name="search" /> Search {lower}
            </>
          }
          placeholder="A name, or a word from the text"
          value={qInput}
          onChange={(e) => onQInput(e.target.value)}
        />
      </div>
      <div aria-live="polite">{body}</div>
    </>
  );
}

/* ── Make it ours (IS-068) ────────────────────────────────────────────── */

function MakeOursDialog({ entry, campaignId, onClose }) {
  const navigate = useNavigate();
  const [title, setTitle] = useState(entry?.name ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const make = async () => {
    setBusy(true);
    setError(null);
    try {
      const made = await makeRuleOurs(entry.id, campaignId, title.trim());
      navigate(`/campaigns/${campaignId}/wiki/${made.lore_entry_id}`);
    } catch (err) {
      setError(err?.message || "The page was not made. Try again.");
      setBusy(false);
    }
  };
  return (
    <Modal
      open={Boolean(entry)}
      onClose={onClose}
      title={`Make “${entry?.name ?? ""}” ours`}
      actions={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" onClick={make} busy={busy} why={!title.trim() ? "Give it a name." : undefined}>
            Make it ours
          </Button>
        </>
      }
    >
      <Field label="Its name here" value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} />
      <p style={{ margin: 0 }}>
        A new wiki page from this entry, for the GMs until you share it. It links back to the rules entry.
      </p>
      {error && <InlineError>{error}</InlineError>}
    </Modal>
  );
}

/* ── The page ─────────────────────────────────────────────────────────── */

export default function Rules() {
  const { id: campaignId } = useParams();
  const { gm } = useIsGm(campaignId);
  const searchId = useId();

  const [setup, setSetup] = useState({ status: "busy", systemKey: null, loaded: false, packs: [] });
  const [attempt, setAttempt] = useState(0);
  const [value, setValue] = useState("");
  const [answer, setAnswer] = useState({ key: null, items: [], failed: false });
  const [searchTry, setSearchTry] = useState(0);
  const [open, setOpen] = useState(null);
  const [ours, setOurs] = useState(null);

  useEffect(() => {
    let gone = false;
    (async () => {
      try {
        const campaign = await fetchCampaign(campaignId);
        const systemKey = campaign?.game_system_ref?.key ?? null;
        if (!systemKey) {
          if (!gone) setSetup({ status: "done", systemKey: null, loaded: false, packs: [] });
          return;
        }
        const [probe, packs] = await Promise.all([
          searchRules(systemKey, campaignId, "", { limit: 1 }),
          loadPacks(campaignId, systemKey),
        ]);
        if (!gone) setSetup({ status: "done", systemKey, loaded: (probe ?? []).length > 0, packs });
      } catch {
        if (!gone) setSetup({ status: "failed", systemKey: null, loaded: false, packs: [] });
      }
    })();
    return () => {
      gone = true;
    };
  }, [campaignId, attempt]);

  const query = value.trim();
  const asking = setup.loaded && query.length >= 2;
  const key = asking ? `${setup.systemKey}|${query}|${searchTry}` : null;

  useEffect(() => {
    if (!asking) return undefined;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      searchRules(setup.systemKey, campaignId, query, { signal: ctrl.signal })
        .then((items) => setAnswer({ key, items: Array.isArray(items) ? items : [], failed: false }))
        .catch((err) => {
          if (err?.name !== "AbortError") setAnswer({ key, items: [], failed: true });
        });
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [asking, setup.systemKey, campaignId, query, key]);

  const answered = key != null && answer.key === key;

  /* ── Browsing: the kinds, and one kind a page at a time (#1240). The URL
     holds kind, page, lvlmin, lvlmax, pack and q, so Back and a link return
     to the same place. ───────────────────────────────────────────────── */
  const [params, setParams] = useSearchParams();
  const kind = params.get("kind") || null;
  const pageNo = Math.max(1, intParam(params.get("page")) ?? 1);
  const lvlMin = intParam(params.get("lvlmin"));
  const lvlMax = intParam(params.get("lvlmax"));
  const packId = params.get("pack") || null;
  const kindQ = (params.get("q") || "").trim();

  /** Change the URL's browse state. A filter or a search goes back to page 1
   *  (unless `page` is in `changes`); a page or a kind is a new history entry. */
  const setBrowse = (changes, { push = false } = {}) => {
    setOpen(null);
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (!("page" in changes)) next.delete("page");
        for (const [k, v] of Object.entries(changes)) {
          if (v == null || v === "") next.delete(k);
          else next.set(k, String(v));
        }
        return next;
      },
      { replace: !push },
    );
  };
  const openKind = (k) => {
    setOpen(null);
    setParams(new URLSearchParams({ kind: k }));
  };

  const [kindsAnswer, setKindsAnswer] = useState({ key: null, data: null, failed: false });
  const [kindsTry, setKindsTry] = useState(0);
  const kindsKey = setup.loaded ? `${setup.systemKey}|${campaignId}|${kindsTry}` : null;
  useEffect(() => {
    if (!kindsKey) return undefined;
    const ctrl = new AbortController();
    fetchRuleKinds(setup.systemKey, campaignId, { signal: ctrl.signal })
      .then((data) => setKindsAnswer({ key: kindsKey, data, failed: false }))
      .catch((err) => {
        if (err?.name !== "AbortError") setKindsAnswer({ key: kindsKey, data: null, failed: true });
      });
    return () => ctrl.abort();
  }, [kindsKey, setup.systemKey, campaignId]);
  const kinds =
    kindsAnswer.key !== kindsKey
      ? { status: "busy", data: null }
      : { status: kindsAnswer.failed ? "failed" : "done", data: kindsAnswer.data };

  // The box follows the URL (Back, a link, a new kind), but never rewrites what
  // is being typed: "drown " and "drown" are the same search.
  const [qInput, setQInput] = useState(kindQ);
  const [seenQ, setSeenQ] = useState(kindQ);
  if (seenQ !== kindQ) {
    setSeenQ(kindQ);
    if (qInput.trim() !== kindQ) setQInput(kindQ);
  }
  useEffect(() => {
    if (qInput.trim() === kindQ) return undefined;
    const timer = setTimeout(() => setBrowse({ q: qInput.trim() }), DEBOUNCE_MS);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qInput, kindQ]);

  const [pageTry, setPageTry] = useState(0);
  const [pageAnswer, setPageAnswer] = useState({ key: null, data: null, failed: false });
  const [range, setRange] = useState({ kind: null, value: null });
  const pageKey = kind && setup.loaded ? [setup.systemKey, kind, kindQ, lvlMin, lvlMax, packId, pageNo, pageTry].join("|") : null;
  useEffect(() => {
    if (!pageKey) return undefined;
    const ctrl = new AbortController();
    fetchRulesPage(setup.systemKey, campaignId, {
      kind,
      q: kindQ,
      levelMin: lvlMin,
      // "to 3" takes in everything below 4: a 5e challenge rating can be ½,
      // and the selects offer whole numbers. Whole-number levels are unchanged.
      levelMax: lvlMax != null ? lvlMax + 0.999 : lvlMax,
      packId,
      page: pageNo,
      signal: ctrl.signal,
    })
      .then((data) => {
        setPageAnswer({ key: pageKey, data, failed: false });
        setRange({ kind, value: wholeRange(data.level_range) });
        // A page past the end (a stale link) is the first page, not an empty list.
        if (!data.items.length && data.total > 0 && pageNo > 1) setBrowse({ page: null });
      })
      .catch((err) => {
        if (err?.name !== "AbortError") setPageAnswer({ key: pageKey, data: null, failed: true });
      });
    return () => ctrl.abort();
  }, [pageKey, setup.systemKey, campaignId, kind, kindQ, lvlMin, lvlMax, packId, pageNo]);
  const pageAnswered = pageKey != null && pageAnswer.key === pageKey;

  // After a page turn the list changes under the pager: put focus at its head.
  const headingRef = useRef(null);
  const focusHead = useRef(false);
  useEffect(() => {
    if (pageAnswered && focusHead.current) {
      focusHead.current = false;
      headingRef.current?.focus();
    }
  }, [pageAnswered]);
  const turnPage = (n) => {
    focusHead.current = true;
    setBrowse({ page: n > 1 ? n : null }, { push: true });
  };

  let results = null;
  if (asking && !answered) results = <Busy>Searching…</Busy>;
  else if (answered && answer.failed)
    results = <InlineError onRetry={() => setSearchTry((n) => n + 1)}>The search did not answer.</InlineError>;
  else if (answered && !answer.items.length)
    results = <p className="rules__none">Nothing in the rules for “{query}”.</p>;
  else if (answered)
    results = (
      <>
        <Label>Rules · {answer.items.length}</Label>
        <ul className="rules__hits">
          {answer.items.map((r) => (
            <Hit key={r.id} r={r} open={open === r.id} onToggle={setOpen} campaignId={campaignId} gm={gm} onMakeOurs={setOurs} />
          ))}
        </ul>
      </>
    );

  let body;
  if (setup.status === "busy") body = <Busy>Loading the rules…</Busy>;
  else if (setup.status === "failed")
    body = (
      <Banner kind="warn" title="The rules did not load" actions={<Button onClick={() => setAttempt((n) => n + 1)}>Try again</Button>}>
        Nothing has changed.
      </Banner>
    );
  else
    body = (
      <>
        {setup.loaded && kind ? (
          <KindOpen
            kind={kind}
            kindInfo={kinds.data?.kinds?.find((k) => k.kind === kind)}
            packs={kinds.data?.packs ?? []}
            filters={{ lvlMin, lvlMax, packId, q: kindQ }}
            range={range.kind === kind ? range.value : null}
            qInput={qInput}
            onQInput={setQInput}
            onFilter={(changes) => setBrowse(changes)}
            onPage={turnPage}
            answer={pageAnswer}
            answered={pageAnswered}
            onRetry={() => setPageTry((n) => n + 1)}
            open={open}
            onToggle={setOpen}
            campaignId={campaignId}
            gm={gm}
            onMakeOurs={setOurs}
            headingRef={headingRef}
          />
        ) : (
          <>
        <Field
          className="rules__search"
          id={searchId}
          type="search"
          label={
            <>
              <Icon name="search" /> Search the rules
            </>
          }
          value={value}
          disabled={!setup.loaded}
          onChange={(e) => {
            setValue(e.target.value);
            setOpen(null);
          }}
        />
        <div className="rules__out" aria-live="polite">
          {setup.loaded ? (
            results
          ) : (
            <p className="muted">
              No rules loaded yet. A GM loads a game system’s content pack in{" "}
              {gm ? (
                <Link className="textlink" to={`/campaigns/${campaignId}/settings/packs`}>Settings → {CONTENT_PACKS}</Link>
              ) : (
                `Settings → ${CONTENT_PACKS}`
              )}
              .
            </p>
          )}
        </div>
        {setup.loaded && !asking && (
          <KindsGrid kinds={kinds} gm={gm} onRetry={() => setKindsTry((n) => n + 1)} onOpen={openKind} />
        )}
        {setup.loaded && (
          <Section title="House rules">
            <p className="rules__house">
              House rules are ordinary pages. <Link className="textlink" to={`/campaigns/${campaignId}/wiki/g/Lore`}>Lore</Link>
            </p>
          </Section>
        )}
          </>
        )}
        {setup.packs.length > 0 && (
          <div className="rules__licence faint">
            {setup.packs.map((p) => (
              <p key={p.id}>
                {p.name}
                {p.licence?.name ? ` · used under the ${p.licence.name}` : ""}
                {p.licence?.notice ? `: “${p.licence.notice.trim()}”` : "."}
              </p>
            ))}
            <p>
              <Link to="/licences">Licences &amp; notices</Link>
            </p>
          </div>
        )}
      </>
    );

  return (
    <Doc
      className="qb qb-wiki"
      label={`The wiki · ${RULES_AND_BESTIARY}`}
      title={RULES_AND_BESTIARY}
      lead="The game system’s rules and creatures, and this table’s house rules."
      meta={
        gm ? (
          <Link className="btn btn--ghost btn--sm" to={`/campaigns/${campaignId}/wiki/new`}>
            <Icon name="add" /> A house rule
          </Link>
        ) : undefined
      }
    >
      {body}
      {ours && <MakeOursDialog entry={ours} campaignId={campaignId} onClose={() => setOurs(null)} />}
    </Doc>
  );
}
