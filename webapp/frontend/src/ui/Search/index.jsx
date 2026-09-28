/**
 * Search — the app bar's search box and the results under it (SH-9, #667; the
 * drawing is the kit's `appsearch` and `searchPanel`).
 *
 *   <Search
 *     value={q}
 *     onChange={setQ}
 *     results={hits}
 *     loading={busy}
 *     onOpen={(r) => navigate(r.href)}
 *     seeAllHref={`/campaigns/${id}/search?q=${encodeURIComponent(q)}`}
 *     transcripts={{ value: deep, onChange: setDeep }}
 *   />
 *
 * It searches one campaign and never crosses between them, which is why the
 * box only exists inside one. The placeholder says "this campaign" and that is
 * the whole of the scoping: the limit is what anyone would assume, so
 * repeating it over every set of results would be noise (settled 15 September).
 *
 * Results are grouped by kind in the kit's order, and the query is marked
 * where it falls, in the title and in the line, so a result says why it was
 * found (CA-096).
 *
 * **There is no combobox here, on purpose.** A combobox promises a value the
 * input takes from the list; these rows are places you go to, and the input
 * keeps what you typed whichever one you pick. So it is an ordinary search box
 * that says it has a dialog (`aria-haspopup`, `aria-controls`) over a
 * `role="dialog"` of ordinary buttons — reachable, announced, and not
 * pretending to be a chooser.
 *
 * Which leaves one gap, and this is how it is filled. `aria-expanded` is the
 * obvious way to say the results are showing, and a `searchbox` may not carry
 * it — ARIA gives it to the roles that expand, and a text box is not one of
 * them (jsx-a11y/role-supports-aria-props, an error here). So the state is
 * said in words instead, in a live region that is always mounted: "3 results",
 * "Nothing found". That is the thing `aria-expanded` would only have said on a
 * re-read, and it says how many.
 *
 * Keyboard (#367): Down from the input moves into the results; Down and Up
 * walk them; Escape closes the panel and keeps the text, with focus back in
 * the box; Enter or Space on a row opens it. Typing again brings the results
 * back.
 *
 * It waits for a second letter (CA-095): one matches most of a campaign, so
 * the panel says so instead of showing everything.
 *
 * Props
 *   value/onChange  the query; onChange takes the string
 *   results         [{ id, kind, title, line, href, icon?, spoken?, gm? }] —
 *                   already filtered by the server, which is what keeps a
 *                   GM-only record from a player rather than anything drawn
 *                   here; `spoken` is a hit inside a transcript (D16) and `gm`
 *                   a GM-only record, each said by a chip on the row
 *   groups          kind → group label; the kit's four by default
 *   groupHref(kind) where "All N in Sessions" goes; with it, a group shows
 *                   three rows and that link, without it every row it has
 *   campaign        the campaign's name, for "Nothing in … for …"
 *   loading         the query is out
 *   error/onRetry   it did not answer
 *   onOpen(result)  a row was chosen
 *   seeAllHref      the whole result page
 *   transcripts     { value, onChange, label?, hint? } — D16's switch, GM only;
 *                   leave it out for a player, who has nothing behind it
 *   placeholder     the box's own words
 *   label           the box's accessible name (screen-reader only); default
 *                   "Search this campaign" is the app bar's own. A narrower
 *                   box built from this component — the wiki's own, scoped to
 *                   `kinds: ["wiki","rule"]` — names what it actually searches
 *                   instead (lane 8 PR P1): the default would tell a reader
 *                   it reaches sessions and people, which it does not.
 */

import { useId, useRef, useState } from "react";
import { cx } from "../cx.js";
import { Icon } from "../Icon/index.jsx";
import { Chip } from "../Chip/index.jsx";
import { Button } from "../Button/index.jsx";
import { Busy } from "../Busy/index.jsx";
import { Toggle } from "../Toggle/index.jsx";
import { useOnClickOutside } from "../useOnClickOutside.js";
/* One popover shape for all three things in the app bar; see Bell. */
import "../Menu/Menu.css";
import "./Search.css";

/* The kit's four kinds, and the order they are drawn in — sessions first,
   because that is what a campaign is made of. */
export const GROUPS = { session: "Sessions", person: "People", wiki: "Wiki", rule: "Rules" };
export const GROUP_ORDER = ["Sessions", "People", "Wiki", "Rules"];
const KIND_ICON = { session: "sessions", person: "people", wiki: "wiki", rule: "rules" };

const TRANSCRIPT_LABEL = "Look inside transcripts";
const TRANSCRIPT_HINT =
  "What people actually said, not just the summaries. Yours alone — a player's results never reach them.";

const ROW = ".sr__row button";
/* The kit shows three of a group and offers the rest. */
const PER_GROUP = 3;

/**
 * marked — the query, wherever it falls in a line. Returns nodes rather than
 * markup: React escapes the text, so the mark is the only thing that can get
 * in, which is what the kit's `esc`-then-mark order is for.
 */
export function marked(text, q) {
  const needle = String(q ?? "").trim();
  const s = String(text ?? "");
  if (!needle) return s;
  const re = new RegExp(needle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
  const out = [];
  let at = 0;
  for (const m of s.matchAll(re)) {
    if (m.index > at) out.push(s.slice(at, m.index));
    out.push(<mark key={m.index}>{m[0]}</mark>);
    at = m.index + m[0].length;
  }
  if (!out.length) return s;
  if (at < s.length) out.push(s.slice(at));
  return out;
}

/** The results, in the kit's order, with anything unrecognised after them. */
function group(results, groups) {
  const by = new Map();
  for (const r of results) {
    const name = groups[r.kind] ?? r.kind;
    if (!by.has(name)) by.set(name, []);
    by.get(name).push(r);
  }
  const rank = (name) => {
    const i = GROUP_ORDER.indexOf(name);
    return i === -1 ? GROUP_ORDER.length : i;
  };
  return [...by.entries()].sort((a, b) => rank(a[0]) - rank(b[0]));
}

export function Search({
  value = "",
  onChange,
  results = [],
  groups = GROUPS,
  groupHref,
  campaign,
  loading = false,
  error = false,
  onRetry,
  onOpen,
  seeAllHref,
  transcripts,
  placeholder = "Search this campaign",
  label = "Search this campaign",
  className,
}) {
  const inputId = useId();
  const panelId = useId();
  const anchorRef = useRef(null);
  const inputRef = useRef(null);
  // Escape closes the panel and keeps the text, so "is there a query" is not
  // on its own enough to say whether the panel is open.
  const [dismissed, setDismissed] = useState(false);
  const open = !dismissed && value.trim().length > 0;

  useOnClickOutside(anchorRef, () => setDismissed(true), open);

  const closeAndReturn = () => {
    setDismissed(true);
    inputRef.current?.focus();
  };

  /* The rows are read from the DOM at the moment of the press, not from a list
     kept in step with the render — the same trick Menu uses, and for the same
     reason: there is only ever one right answer to "what is next". */
  const move = (from, step) => {
    const rows = Array.from(anchorRef.current?.querySelectorAll(ROW) ?? []);
    if (!rows.length) return;
    const i = rows.indexOf(from);
    rows[(i + step + rows.length) % rows.length]?.focus();
  };

  const onInputKeyDown = (e) => {
    if (e.key === "Escape") {
      if (!open) return;
      // Prevented, because a `type="search"` box empties itself on Escape and
      // the text is the thing the reader asked to keep. Only while something
      // is open, so a second Escape still does what the browser does.
      e.preventDefault();
      setDismissed(true);
      return;
    }
    if (e.key !== "ArrowDown" || !open) return;
    const first = anchorRef.current?.querySelector(ROW);
    if (!first) return;
    e.preventDefault();
    first.focus();
  };

  const onRowKeyDown = (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      closeAndReturn();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      move(e.currentTarget, 1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      move(e.currentTarget, -1);
    }
  };

  const q = value.trim();
  const short = q.length === 1;
  const grouped = group(results, groups);
  let said;
  if (short) said = "One more letter";
  else if (error) said = "Search is not answering";
  else if (!results.length) said = "Nothing found";
  else said = results.length === 1 ? "1 result" : `${results.length} results`;

  let body;
  if (short) {
    body = <p className="menu__empty">One more letter. A single one matches most of the campaign.</p>;
  } else if (loading) {
    body = (
      /* A div, not the kit's <p>: Busy is a paragraph of its own. */
      <div className="menu__empty">
        <Busy>Searching…</Busy>
      </div>
    );
  } else if (error) {
    body = (
      <div className="menu__empty sr__err">
        <p>Search is not answering.</p>
        <Button size="sm" onClick={onRetry}>
          Try again
        </Button>
      </div>
    );
  } else if (!results.length) {
    body = <p className="menu__empty">{campaign ? `Nothing in ${campaign} for “${q}”.` : `Nothing for “${q}”.`}</p>;
  } else {
    body = grouped.map(([name, rows]) => {
      const more = groupHref ? rows.length - PER_GROUP : 0;
      const shown = more > 0 ? rows.slice(0, PER_GROUP) : rows;
      return (
        <div className="sr__group" key={name}>
          <span className="label">
            {name} · {rows.length}
          </span>
          <ul className="sr">
            {shown.map((r) => (
              <li className="sr__row" key={r.id}>
                <button type="button" onClick={() => onOpen?.(r)} onKeyDown={onRowKeyDown}>
                  <Icon name={r.icon ?? KIND_ICON[r.kind] ?? "note"} className="sr__icon" />
                  <span className="sr__body">
                    <span className="sr__title">
                      <span>{marked(r.title, value)}</span>
                      {/* A hit inside a transcript says so (D16), and a
                          GM-only record says so (the kit's chips). */}
                      {r.spoken && <Chip icon="record">Spoken</Chip>}
                      {r.gm && (
                        <Chip kind="gm" icon="gm-only">
                          GM only
                        </Chip>
                      )}
                    </span>
                    <span className="sr__line">{marked(r.line, value)}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {more > 0 && (
            <a className="btn btn--sm btn--ghost sr__all" href={groupHref(shown[0].kind)}>
              All {rows.length} in {name}
            </a>
          )}
        </div>
      );
    });
  }

  return (
    <span className={cx("anchor", "appsearch-anchor", className)} ref={anchorRef}>
      <form
        className="appsearch"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
        }}
      >
        <Icon name="search" className="appsearch__icon" />
        <label className="sr-only" htmlFor={inputId}>
          {label}
        </label>
        <input
          id={inputId}
          ref={inputRef}
          type="search"
          className="appsearch__input"
          value={value}
          placeholder={placeholder}
          autoComplete="off"
          aria-controls={open ? panelId : undefined}
          aria-haspopup="dialog"
          onChange={(e) => {
            setDismissed(false);
            onChange?.(e.target.value);
          }}
          onClick={() => setDismissed(false)}
          onKeyDown={onInputKeyDown}
        />
      </form>
      {/* Always mounted, so a change in it is heard; silent while the query is
          out, because the panel's own Busy line says that. */}
      <span className="sr-only" role="status">
        {open && !loading ? said : ""}
      </span>
      {open && (
        <div id={panelId} className="menu menu--wide" role="dialog" aria-label="Search results">
          <div className="menu__scroll">{body}</div>
          {seeAllHref && results.length > 1 && !loading && !error && !short && (
            <div className="menu__foot">
              <a className="btn btn--sm btn--ghost sr__all" href={seeAllHref}>
                See all {results.length} results
              </a>
            </div>
          )}
          {/* D16's switch: a switch on the one search, not a second box, and
              off by default — most searches are for a name, and reading a
              hundred hours of speech is slower and noisier. */}
          {transcripts && !short && (
            <div className="menu__foot sr__tog">
              <Toggle
                label={transcripts.label ?? TRANSCRIPT_LABEL}
                hint={transcripts.hint ?? TRANSCRIPT_HINT}
                checked={Boolean(transcripts.value)}
                onChange={transcripts.onChange}
              />
            </div>
          )}
        </div>
      )}
    </span>
  );
}
