/**
 * The rules, browsed (#1240, #1241): the pieces a campaign's Rules page
 * (`Rules.jsx`), the server's rules library (`pages/library/RulesLibrary.jsx`)
 * and Admin's browse of one pack (`pages/admin/AdminPackBrowse.jsx`) share.
 *
 * The three differ in where the data comes from and in what an opened record
 * offers, and in nothing else, so those are the two parameters:
 *
 *   - a data source: `fetchKinds(signal)`, `fetchPage(args)` and, for a record,
 *     `load(id, signal)` — each page closes over its own campaign, game system
 *     or pack;
 *   - `actions(entry)`: the buttons under an opened record, or nothing.
 *
 * The state is in the URL (kind, page, lvlmin, lvlmax, pack, q, open), so Back
 * and a link return to the same place. `keep` names the params a page owns
 * besides (the library's `system`) that opening a kind must not drop.
 */

import { useEffect, useId, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import ReactMarkdown from "react-markdown";
import { Busy, Button, Chip, Field, Fold, Icon, InlineError, KV, Pager } from "../../ui/index.js";
import { FilterControl, FilterControls, useNarrow } from "./rulesFilters.jsx";
import { LICENCES_AND_NOTICES } from "../../vocabulary.js";
import "./Rules.css";

export const DEBOUNCE_MS = 250;

/** The newest `fn`, for an effect that must not re-run when only the closure changes. */
function useLatest(fn) {
  const ref = useRef(fn);
  useEffect(() => {
    ref.current = fn;
  });
  return ref;
}

/** "Creature 2", "Condition", "Skill action"; a PF2e cantrip is "Cantrip 7",
 * as the books print it: its level is the rank it heightens to, and "Spell 7"
 * read as a seventh-rank spell (#1242 render check). */
export function kindWord(r) {
  const k = String(r.kind ?? "").replace(/_/g, " ");
  const cantrip = k === "spell" && (r.traits ?? []).some((t) => String(t).toLowerCase() === "cantrip");
  const word = cantrip ? "Cantrip" : k ? k[0].toUpperCase() + k.slice(1) : "Rule";
  return r.level != null ? `${word} ${r.level}` : word;
}

/**
 * A summary as one plain line. Pack text is markdown (#1301) and a row's
 * summary is cut from it, so "**Area** 1 cubic foot" showed its asterisks;
 * a list row has no room for formatting, so the marks are dropped.
 */
export function plainSummary(text) {
  return String(text ?? "")
    .replace(/^\s{0,3}#{1,6}\s+/gm, "")
    .replace(/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/gm, " ")
    .replace(/\*\*(.+?)\*\*|__(.+?)__/g, "$1$2")
    .replace(/(^|[^*\w])\*(?!\s)(.+?)\*(?!\w)/g, "$1$2")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/\s+/g, " ")
    .trim();
}

export const fmt = (n) => Number(n).toLocaleString("en-GB");

/** "A", "A and B", "A, B and C". */
export const listNames = (names) =>
  names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;

/** A whole number from the URL, or null. */
export const intParam = (v) => {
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

/** The licence a record's text is used under, and the credit it requires
 *  (#1741): the server sends the record's own, or its pack's. */
function RecordLicence({ licence }) {
  const name = licence?.name;
  const notice = licence?.notice?.trim();
  if (!name && !notice) return null;
  if (!notice) return <p className="faint rule-open__src">Used under the {name}.</p>;
  return (
    <Fold summary={name ? `Used under the ${name}` : "The credit it carries"}>
      <p className="faint rule-open__src rule-open__credit">{notice}</p>
    </Fold>
  );
}

/** The foot of a rules page (IS-178, IS-392, D64): each pack with its licence
 *  and the notice that licence requires, then any its records carry
 *  themselves, which a pack made of several documents has instead (#1741). */
export function PackLicences({ packs }) {
  if (!packs.length) return null;
  const said = (l) => `${l?.name ? ` · used under the ${l.name}` : ""}${l?.notice ? `: “${l.notice.trim()}”` : "."}`;
  return (
    <div className="rules__licence faint">
      {packs.map((p) => {
        const own = p.licence?.name || p.licence?.notice ? [p.licence] : [];
        const all = [...own, ...(p.record_licences ?? [])];
        return (all.length ? all : [null]).map((l) => (
          <p key={`${p.id}|${l?.id}|${l?.name}|${l?.notice}`}>
            {p.name}
            {said(l)}
          </p>
        ));
      })}
      <p>
        <Link to="/licences">{LICENCES_AND_NOTICES}</Link>
      </p>
    </div>
  );
}

/** A record, opened in place. `entry` is `{load(id, signal), actions(entry)?}`. */
export function EntryOpen({ hit, entry: source }) {
  const [state, setState] = useState({ id: null, entry: null, failed: false });
  const load = useLatest(source.load);
  useEffect(() => {
    const ctrl = new AbortController();
    load
      .current(hit.id, ctrl.signal)
      .then((entry) => setState({ id: hit.id, entry, failed: false }))
      .catch((err) => {
        if (err?.name !== "AbortError") setState({ id: hit.id, entry: null, failed: true });
      });
    return () => ctrl.abort();
  }, [source.scope, hit.id]);

  if (state.id !== hit.id) return <Busy>Opening it…</Busy>;
  if (state.failed) return <p className="muted">It didn’t open. Close it and try again.</p>;
  const e = state.entry;
  // A stat envelope, `{system, schema_version, values}` (reference/adapters).
  const values = e.stats && typeof e.stats.values === "object" ? e.stats.values : null;
  const stats = values ? Object.entries(values).filter(([, v]) => v != null && v !== "") : [];
  const creature = e.kind === "creature" && stats.length > 0;
  const body = String(e.body_md || e.summary || "").trim();
  const actions = source.actions ? source.actions(e) : null;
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
      {body && <RuleText>{body}</RuleText>}
      <p className="faint rule-open__src">{sourceLine(e)}</p>
      <RecordLicence licence={e.licence} />
      {actions && <div className="rule-open__acts">{actions}</div>}
    </div>
  );
}

/* ── A record's text (#1301) ──────────────────────────────────────────── */

/**
 * A pack's text is markdown: bold names of abilities, `---` between them,
 * lists. It was drawn as plain paragraphs, markup and all. react-markdown
 * draws it with no raw HTML (a `<script>` in a pack is shown as words, never
 * run) and no pictures: a picture's address in a pack would be fetched by
 * every reader's browser from wherever it points, the same leak D297 closed
 * for wiki pages, so one is drawn as its alt text. Headings in a pack's text
 * sit under this page's own, so they come down to bold paragraphs.
 */
const RULE_TEXT_COMPONENTS = {
  img: ({ alt }) => (alt ? <span>{alt}</span> : null),
  h1: ({ children }) => <p><b>{children}</b></p>,
  h2: ({ children }) => <p><b>{children}</b></p>,
  h3: ({ children }) => <p><b>{children}</b></p>,
  h4: ({ children }) => <p><b>{children}</b></p>,
  h5: ({ children }) => <p><b>{children}</b></p>,
  h6: ({ children }) => <p><b>{children}</b></p>,
  a: ({ href, children }) => (
    <a className="textlink" href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  ),
};

export function RuleText({ children }) {
  return (
    <div className="rule-open__text">
      <ReactMarkdown skipHtml components={RULE_TEXT_COMPONENTS}>
        {children}
      </ReactMarkdown>
    </div>
  );
}

/* ── One hit, a row: the search's and a kind's list alike ─────────────── */

export function Hit({ r, open, onToggle, entry }) {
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
        {r.visibility === "gm" && <Chip kind="gm">GMs only</Chip>}
      </div>
      {r.summary && <p className="rules__sum">{plainSummary(r.summary)}</p>}
      <p className="faint rules__src">{r.source?.pack_name}</p>
      {open && <EntryOpen hit={r} entry={entry} />}
    </li>
  );
}

/* ── Browse: the kinds, with nothing typed ────────────────────────────── */

/** `children` sit between the tiles and the GM note (a door to somewhere else). */
export function KindsGrid({ kinds, gm, onRetry, onOpen, heading = "Browse", children }) {
  // `heading={null}` leaves the head off (the prep drawer, whose tabs say it).
  if (kinds.status === "busy") return <Busy>Loading the kinds…</Busy>;
  if (kinds.status === "failed") return <InlineError onRetry={onRetry}>The kinds didn’t load.</InlineError>;
  const { kinds: list = [], packs = [], gm_only_total: gmOnly = 0 } = kinds.data ?? {};
  if (!list.length) return null;
  return (
    <>
      {heading && (
        <div className="rkhead">
          <h2>{heading}</h2>
          {packs.length > 0 && <span className="faint">{listNames(packs.map((p) => p.name))}</span>}
        </div>
      )}
      <ul className="rk">
        {list.map((k) => (
          <li key={k.kind}>
            <button type="button" className="rk__b" data-kind={k.kind} onClick={() => onOpen(k.kind)}>
              <b>{k.label}</b>
              <span className="rk__n">{fmt(k.count)}</span>
            </button>
          </li>
        ))}
      </ul>
      {children}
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
export function wholeRange(r) {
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

export function KindOpen({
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
  entry,
  headingRef,
  backSearch = "",
  fvals = {},
  sort = null,
  sysFilters = null,
  // The prep drawer's (#1243): its own rows, a Back that is a button (its state
  // is not in the address), the filters always folded, and a note for the head.
  renderRow = null,
  onBack = null,
  alwaysFold = false,
  note = null,
}) {
  const searchId = useId();
  const foldId = useId();
  const sortId = useId();
  const toggleRef = useRef(null);
  const narrow = useNarrow();
  const [folded, setFolded] = useState(false);
  const raw = kindInfo?.label ?? String(kind).replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
  const lower = raw.toLowerCase();
  const { lvlMin, lvlMax, packId, q } = filters;
  const data = answered && !answer.failed ? answer.data : null;
  const pages = data ? Math.max(1, Math.ceil(data.total / (data.per_page || 50))) : 1;
  const hasLevel = lvlMin != null || lvlMax != null;

  // The system's own filters (#1242). A range that `replaces` level (Rank, CR)
  // takes level's place; the rest follow, in the order the API gives.
  const sys = sysFilters?.filters ?? [];
  const sorts = sysFilters?.sorts ?? [];
  const repl = sys.find((f) => f.replaces === "level") ?? null;
  const rest = sys.filter((f) => f !== repl);
  const onSet = (key, value) => onFilter({ [`f_${key}`]: value });
  const fvalKeys = Object.keys(fvals);
  const setCount = fvalKeys.length + (hasLevel && !repl ? 1 : 0) + (q ? 1 : 0);
  const showSet = setCount > 0 && (sys.length > 0 || fvalKeys.length > 0);
  const clearAll = () =>
    onFilter({ lvlmin: null, lvlmax: null, q: null, ...Object.fromEntries(fvalKeys.map((k) => [`f_${k}`, null])) });
  // Folded on a phone: how many of the folded filters are set.
  // In a narrow place (Find, Prep's drawer) the pack choice folds too: two
  // long pack names took two whole lines above the list (#1243 render check).
  const packsFold = alwaysFold && packs.length > 1;
  const foldSet = rest.filter((f) => fvals[f.key] != null).length + (packsFold && packId ? 1 : 0);
  const folds = (narrow || alwaysFold) && (rest.length > 0 || packsFold);
  const sortOn = sort ?? "name";
  const packRow = (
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
  );

  let body;
  if (!answered) body = <Busy>Loading {lower}…</Busy>;
  else if (answer.failed)
    body = (
      <InlineError onRetry={onRetry}>The {lower} didn’t load. Your filters are kept.</InlineError>
    );
  else if (folds && folded) body = null;
  else if (!data.items.length)
    body = (
      <p className="rules__none">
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
        {sorts.length > 1 && (
          <div className="fsortrow">
            <label className="fsort" htmlFor={sortId}>
              Sort
              <select
                className="field"
                id={sortId}
                value={sortOn}
                onChange={(e) => onFilter({ sort: e.target.value === "name" ? null : e.target.value })}
              >
                {sorts.map((o) => (
                  <option key={o.key} value={o.key}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}
        <ul className="rules__hits">
          {data.items.map((r) =>
            renderRow ? (
              renderRow(r)
            ) : (
              <Hit key={r.id} r={r} open={open === r.id} onToggle={onToggle} entry={entry} />
            ),
          )}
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
        {onBack ? (
          <button type="button" className="linkish" onClick={onBack}>
            ‹ All kinds
          </button>
        ) : (
          <Link className="textlink" to={{ search: backSearch }}>
            ‹ All kinds
          </Link>
        )}
      </p>
      <div className="rkhead">
        <h2 ref={headingRef} tabIndex={-1}>
          {raw}
        </h2>
        {data && <span className="rk__n">{fmt(data.total)}</span>}
        {note && <span className="faint">· {note}</span>}
        {showSet && (
          <>
            <span className="faint">· {setCount} set</span>
            <Button variant="ghost" size="sm" onClick={clearAll}>
              Clear them
            </Button>
          </>
        )}
      </div>
      <div className={sys.length ? "rkf rkf--sys" : "rkf"} role="group" aria-label={`Filter ${lower}`}>
        {repl && <FilterControl f={repl} fvals={fvals} onSet={onSet} />}
        {!repl && (range || hasLevel) && (
          <div className="form__row">
            <span className="label">Level</span>
            <div className="rkf__lvl">
              <LevelSelect label="Lowest level" value={lvlMin} range={range} onChange={(v) => onFilter({ lvlmin: v, ...(v != null && lvlMax != null && v > lvlMax ? { lvlmax: v } : {}) })} />
              <span>to</span>
              <LevelSelect label="Highest level" value={lvlMax} range={range} onChange={(v) => onFilter({ lvlmax: v, ...(v != null && lvlMin != null && v < lvlMin ? { lvlmin: v } : {}) })} />
            </div>
          </div>
        )}
        {packs.length > 1 && !packsFold && packRow}
        {!folds && <FilterControls filters={rest} fvals={fvals} onSet={onSet} />}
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
        {folds && (
          <div>
            <Button
              ref={toggleRef}
              size="sm"
              aria-expanded={folded}
              aria-controls={foldId}
              onClick={() => setFolded((v) => !v)}
            >
              {`Filters (${foldSet})`}
            </Button>
          </div>
        )}
      </div>
      {folds && folded && (
        <div className="ffold" id={foldId} role="group" aria-label="Filters">
          <div className="spread">
            <b>Filters</b>
            <Button
              variant="primary"
              size="sm"
              onClick={() => {
                setFolded(false);
                toggleRef.current?.focus();
              }}
            >
              Close filters
            </Button>
          </div>
          {packsFold && packRow}
          <FilterControls filters={rest} fvals={fvals} onSet={onSet} />
          {showSet && (
            <p className="ffold__clear">
              <Button variant="ghost" size="sm" onClick={clearAll}>
                Clear them
              </Button>
            </p>
          )}
        </div>
      )}
      <FoundLine n={answered && !answer.failed ? data.total : null} />
      {body}
    </>
  );
}

/** What a search or a filter found, said in a line of its own: the list itself
 *  isn't read out, however long it is (#1723). `n` null: nothing to say yet. */
export function FoundLine({ n }) {
  return (
    <p className="sr-only" role="status">
      {n == null ? "" : n === 0 ? "No results" : n === 1 ? "1 result" : `${fmt(n)} results`}
    </p>
  );
}

/* ── The search, with no kind open ────────────────────────────────────── */

/** A debounced search over everything, for a box with 2+ characters in it.
 *  `run(query, signal)` answers a list. `scope` changes when the source does. */
export function useRulesSearch({ enabled, scope, value, run }) {
  const query = value.trim();
  const asking = enabled && query.length >= 2;
  const [tryN, setTryN] = useState(0);
  const [answer, setAnswer] = useState({ key: null, items: [], failed: false });
  const key = asking ? `${scope}|${query}|${tryN}` : null;
  const runRef = useLatest(run);
  useEffect(() => {
    if (!asking) return undefined;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      runRef
        .current(query, ctrl.signal)
        .then((items) => setAnswer({ key, items: Array.isArray(items) ? items : [], failed: false }))
        .catch((err) => {
          if (err?.name !== "AbortError") setAnswer({ key, items: [], failed: true });
        });
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [asking, query, key]);
  return { query, asking, answered: key != null && answer.key === key, answer, retry: () => setTryN((n) => n + 1) };
}

/** `useSearchParams`' shape, held in state: `[params, setParams]`. */
function useMemoryParams() {
  const [params, set] = useState(() => new URLSearchParams());
  const setParams = (next) =>
    set((prev) => new URLSearchParams(typeof next === "function" ? next(new URLSearchParams(prev)) : next));
  return [params, setParams];
}

/* ── The URL's browse state, and what it fetches ──────────────────────── */

/**
 * `enabled` is false until the page knows there is something to browse;
 * `scope` is a string that changes with the source (system, campaign, pack);
 * `fetchKinds(signal)` and `fetchPage(args)` (args: kind, q, levelMin, levelMax,
 * packId, page, signal) answer the stage 1 shapes.
 */
export function useRulesBrowse({ enabled, scope, fetchKinds, fetchPage, fetchFilters, keep = [], memory = false }) {
  // `memory` holds the same state in the component instead of the address (the
  // prep drawer, #1243: the page owns its URL). Same shape, same code below.
  const routed = useSearchParams();
  const held = useMemoryParams();
  const [params, setParams] = memory ? held : routed;
  const kind = params.get("kind") || null;
  const pageNo = Math.max(1, intParam(params.get("page")) ?? 1);
  const lvlMin = intParam(params.get("lvlmin"));
  const lvlMax = intParam(params.get("lvlmax"));
  const packId = params.get("pack") || null;
  const kindQ = (params.get("q") || "").trim();
  const open = params.get("open") || null;
  // The system's own filters and the sort, in the address (#1242): `f_tradition=occult`.
  const fvals = {};
  for (const [k, v] of params) if (k.startsWith("f_") && k.length > 2 && v) fvals[k.slice(2)] = v;
  const fvalsKey = JSON.stringify(fvals);
  const sort = params.get("sort") || null;

  const keptParams = () => {
    const kept = new URLSearchParams();
    for (const k of keep) if (params.get(k)) kept.set(k, params.get(k));
    return kept;
  };
  const backSearch = keptParams().toString() ? `?${keptParams().toString()}` : "";

  /** Open or close a row: `open` in the URL, replacing the entry. */
  const setOpen = (id) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (id) next.set("open", id);
        else next.delete("open");
        return next;
      },
      { replace: true },
    );

  /** Change the URL's browse state. A filter or a search goes back to page 1
   *  (unless `page` is in `changes`); a page or a kind is a new history entry. */
  const setBrowse = (changes, { push = false } = {}) => {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.delete("open");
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
  /** `presets` are params the kind opens with (the prep drawer's party range). */
  const openKind = (k, presets = {}) => {
    const next = keptParams();
    next.set("kind", k);
    for (const [pk, pv] of Object.entries(presets)) if (pv != null && pv !== "") next.set(pk, String(pv));
    setParams(next);
  };
  /** Back to the kinds. */
  const closeKind = () => setParams(keptParams());

  const kindsFn = useLatest(fetchKinds);
  const pageFn = useLatest(fetchPage);

  const [kindsAnswer, setKindsAnswer] = useState({ key: null, data: null, failed: false });
  const [kindsTry, setKindsTry] = useState(0);
  const kindsKey = enabled ? `${scope}|${kindsTry}` : null;
  useEffect(() => {
    if (!kindsKey) return undefined;
    const ctrl = new AbortController();
    kindsFn
      .current(ctrl.signal)
      .then((data) => setKindsAnswer({ key: kindsKey, data, failed: false }))
      .catch((err) => {
        if (err?.name !== "AbortError") setKindsAnswer({ key: kindsKey, data: null, failed: true });
      });
    return () => ctrl.abort();
  }, [kindsKey]);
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
  const pageKey =
    kind && enabled ? [scope, kind, kindQ, lvlMin, lvlMax, packId, fvalsKey, sort, pageNo, pageTry].join("|") : null;
  useEffect(() => {
    if (!pageKey) return undefined;
    const ctrl = new AbortController();
    pageFn
      .current({
        kind,
        q: kindQ,
        levelMin: lvlMin,
        // "to 3" takes in everything below 4: a 5e challenge rating can be ½,
        // and the selects offer whole numbers. Whole-number levels are unchanged.
        levelMax: lvlMax != null ? lvlMax + 0.999 : lvlMax,
        packId,
        fvals,
        sort,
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pageKey]);
  const pageAnswered = pageKey != null && pageAnswer.key === pageKey;

  // What the kind offers for the filters set so far: the controls, their
  // counts and the sorts. A superseded request is aborted; the last answer
  // stays on screen meanwhile so the row does not jump. A failure leaves the
  // kind as stage 1 drew it.
  const filtersFn = useLatest(fetchFilters ?? (() => Promise.resolve(null)));
  const [filtersAnswer, setFiltersAnswer] = useState({ kind: null, data: null });
  const filtersKey =
    kind && enabled && fetchFilters ? [scope, kind, kindQ, lvlMin, lvlMax, packId, fvalsKey].join("|") : null;
  useEffect(() => {
    if (!filtersKey) return undefined;
    const ctrl = new AbortController();
    filtersFn
      .current({
        kind,
        q: kindQ,
        levelMin: lvlMin,
        levelMax: lvlMax != null ? lvlMax + 0.999 : lvlMax,
        packId,
        fvals,
        signal: ctrl.signal,
      })
      .then((data) => setFiltersAnswer({ kind, data: data && Array.isArray(data.filters) ? data : null }))
      .catch((err) => {
        if (err?.name !== "AbortError") setFiltersAnswer((prev) => (prev.kind === kind ? prev : { kind, data: null }));
      });
    return () => ctrl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filtersKey]);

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

  return {
    kind,
    open,
    setOpen,
    openKind,
    closeKind,
    kinds,
    retryKinds: () => setKindsTry((n) => n + 1),
    /** Spread onto `KindOpen` (add `entry`). */
    kindOpen: {
      kind,
      kindInfo: kinds.data?.kinds?.find((k) => k.kind === kind),
      packs: kinds.data?.packs ?? [],
      filters: { lvlMin, lvlMax, packId, q: kindQ },
      range: range.kind === kind ? range.value : null,
      qInput,
      onQInput: setQInput,
      onFilter: (changes) => setBrowse(changes),
      onPage: turnPage,
      answer: pageAnswer,
      answered: pageAnswered,
      onRetry: () => setPageTry((n) => n + 1),
      open,
      onToggle: setOpen,
      headingRef,
      backSearch,
      fvals,
      sort,
      sysFilters: filtersAnswer.kind === kind ? filtersAnswer.data : null,
    },
  };
}
