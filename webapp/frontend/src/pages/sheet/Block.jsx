/**
 * The block (lane 11 PR 12, #737; IS-419, IS-422; the drawing's "Odile Marsh,
 * the block on her page" and the table card): a sheet's projection
 * (`LoreEntry.stats`, contract §3.7) drawn in the system's own order, from
 * the lines the server rendered. Nothing here works a number out.
 *
 * The server has already dropped what this reader may not read (a player
 * gets the party's lines only). A GM gets every line and each one's audience,
 * so `gm` draws which the party can read and which are the GM's until shown:
 * a GM-only line has the GM rule down its side and says so to a screen
 * reader, and a line of rows (strikes) marks the columns the party does not
 * read — "Strikes: names only" shows the names plain and the numbers as the
 * GM's (D206). `Legend` explains the two marks.
 */

import { Icon, cx } from "../../ui/index.js";
import { GM_ONLY_UNTIL_SHOWN, THE_PARTY_MAY_SEE } from "../../vocabulary.js";
import "./Block.css";

const PUBLIC = new Set(["table", "party"]);

/** Whether stats are a sheet's projection with a block to draw. */
export const isBlock = (stats) => stats?.kind === "sheet" && Array.isArray(stats.block);

const audienceOf = (stats, key) => stats?.visibility?.[key]?.kind ?? null;

/** Whether the party reads a column of a line of rows. */
function columnShown(stats, line, col) {
  return PUBLIC.has(audienceOf(stats, `${line.fields[0]}[*].${col}`));
}

/**
 * Whether the party reads this line: every field of it is the table's or the
 * party's — or, for a line of rows, at least one column is. A reader handed
 * no audiences (a player: the server filtered already) reads every line.
 */
export function lineShown(stats, line) {
  if (!stats?.visibility) return true;
  const fields = line.fields ?? [];
  if (!fields.length) return true;
  if (Array.isArray(line.rows) && fields.length === 1) {
    return (line.columns ?? []).some((c) => columnShown(stats, line, c));
  }
  return fields.every((f) => PUBLIC.has(audienceOf(stats, f)));
}

/** A row's cells as the server orders them: a kind leads, the name, then the rest. */
function orderedCells(cells, columns) {
  const keys = [...new Set([...(columns ?? []), ...Object.keys(cells)])].filter((k) => cells[k]);
  const lead = keys.filter((k) => k === "kind");
  const head = keys.filter((k) => k === "name" || k === "label");
  const rest = keys.filter((k) => k !== "kind" && k !== "name" && k !== "label");
  return [...lead, ...head, ...rest];
}

const capital = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);

/** One row of a line of rows, with the columns the party does not read marked as the GM's. */
function RowCells({ stats, line, cells }) {
  const keys = orderedCells(cells, line.columns);
  return keys.map((k, i) => {
    const text = k === "kind" ? capital(cells[k]) : cells[k];
    const hidden = !columnShown(stats, line, k);
    return (
      <span key={k}>
        {i > 0 && " "}
        {hidden ? (
          <span className="sb__gm">
            {text}
            <span className="sr-only"> (GM only)</span>
          </span>
        ) : (
          text
        )}
      </span>
    );
  });
}

function Mark({ shown }) {
  return shown ? (
    <span className="sb__mark" title={THE_PARTY_MAY_SEE}>
      <Icon name="good" />
      <span className="sr-only"> ({THE_PARTY_MAY_SEE})</span>
    </span>
  ) : (
    <span className="sr-only"> (GM only)</span>
  );
}

function Line({ stats, line, gm, compact }) {
  const shown = gm ? lineShown(stats, line) : true;
  const cls = cx("sb__line", gm && !shown && "gmline");
  const label = line.label ? <b>{line.label}</b> : null;
  const mark = gm ? <Mark shown={shown} /> : null;
  switch (line.type) {
    case "rule":
      return <hr className="sb__rule" />;
    case "traits":
      return (line.items ?? []).length ? (
        <div className={cx("sb__traits", gm && !shown && "gmline")}>
          {line.items.map((t) => (
            <span key={t} className="sb__trait">
              {t}
            </span>
          ))}
          {mark}
        </div>
      ) : null;
    case "table":
    case "list": {
      const rows = gm && Array.isArray(line.rows) && (line.fields ?? []).length === 1 ? line.rows : null;
      const items = line.items ?? [];
      if (!items.length) return null;
      if (compact || !rows) {
        if (compact) {
          return (
            <p className={cls}>
              {label} {items.join(", ")}
              {mark}
            </p>
          );
        }
        return items.map((item, i) => (
          <p key={i} className={cls}>
            {i === 0 && label} {item}
            {i === items.length - 1 && mark}
          </p>
        ));
      }
      return rows.map((cells, i) => (
        <p key={i} className={cls}>
          {i === 0 && label} <RowCells stats={stats} line={line} cells={cells} />
          {i === rows.length - 1 && mark}
        </p>
      ));
    }
    case "heading":
      return null; // drawn as the bar
    default:
      if (!line.text) return null;
      return (
        <p className={cls}>
          {label} {line.text}
          {mark}
        </p>
      );
  }
}

/**
 * @param stats    the projection (`LoreEntry.stats`), filtered for this reader
 * @param gm       draw who reads which line (the GM's view)
 * @param compact  a card: the lines of rows on one line each, no outer frame
 * @param title    the name, when the reader cannot read the heading's (a card's title)
 */
export function Block({ stats, gm = false, compact = false, title, className }) {
  if (!isBlock(stats)) return null;
  const lines = stats.block;
  const heading = lines.find((l) => l.type === "heading");
  const name = heading?.text || title || "";
  const headingShown = heading && gm ? lineShown(stats, heading) : true;
  return (
    <section className={cx("sb", compact && "sb--compact", className)} aria-label={name ? `Stat block: ${name}` : "Stat block"}>
      {(name || heading?.level) && (
        <div className={cx("sb__bar", gm && heading && !headingShown && "gmline")}>
          <span className="sb__name">{name}</span>
          {heading?.level && <span className="sb__lvl">{heading.level}</span>}
          {gm && heading && <Mark shown={headingShown} />}
        </div>
      )}
      {lines.map((line, i) => (
        <Line key={i} stats={stats} line={line} gm={gm} compact={compact} />
      ))}
    </section>
  );
}

/** "GM only until shown" and "the party may see": the two marks the GM's block draws. */
export function Legend() {
  return (
    <div className="sb-legend">
      <span>
        <i className="sb-legend__gm" aria-hidden="true" />
        {GM_ONLY_UNTIL_SHOWN}
      </span>
      <span>
        <Icon name="good" /> {THE_PARTY_MAY_SEE}
      </span>
    </div>
  );
}
