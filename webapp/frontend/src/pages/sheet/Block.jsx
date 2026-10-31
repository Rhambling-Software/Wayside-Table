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
import { withCosts } from "./cost.jsx";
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
            {withCosts(text)}
            <span className="sr-only"> (GMs only)</span>
          </span>
        ) : (
          withCosts(text)
        )}
      </span>
    );
  });
}

/** "−2": a signed figure with a true minus sign. */
const signedBy = (n) => (n < 0 ? `−${Math.abs(n)}` : `+${n}`);

/**
 * What a condition did to this line's figures — "(frightened −2)" — from the
 * server's own derivation (`line.adjusted`). Said once per condition and
 * amount, so a line of several figures does not repeat itself.
 */
function Adjusted({ line }) {
  const notes = [...new Set((line.adjusted ?? []).map((a) => `${a.because} ${signedBy(a.by)}`))];
  if (!notes.length) return null;
  return <span className="sb__adj"> ({notes.join(", ")})</span>;
}

/** The mark of a line the party does not read: an icon, and the words for a screen reader (never colour alone). */
function GmOnly() {
  return (
    <span className="sb__gmtag" title="GMs only">
      <Icon name="gm-only" />
      <span className="sr-only"> (GMs only)</span>
    </span>
  );
}

function Mark({ shown }) {
  return shown ? (
    <span className="sb__mark" title={THE_PARTY_MAY_SEE}>
      <Icon name="good" />
      <span className="sr-only"> ({THE_PARTY_MAY_SEE})</span>
    </span>
  ) : (
    <GmOnly />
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
              {label} {withCosts(items.join(", "))}
              <Adjusted line={line} />
              {mark}
            </p>
          );
        }
        return items.map((item, i) => (
          <p key={i} className={cls}>
            {i === 0 && label} {withCosts(item)}
            {i === items.length - 1 && <Adjusted line={line} />}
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
          {label} {withCosts(line.text)}
          <Adjusted line={line} />
          {mark}
        </p>
      );
  }
}

const isGlance = (line) => line.type === "heading" || line.type === "traits";

/**
 * @param stats    the projection (`LoreEntry.stats`), filtered for this reader
 * @param gm       draw who reads which line (the GM's view)
 * @param compact  a card: the lines of rows on one line each, no outer frame
 * @param title    the name, when the reader cannot read the heading's (a card's title)
 * @param part     a card draws the block in two parts, its name being the card's
 *                 own title: "glance" is the level and the traits on one
 *                 wrapped row, "rest" every other line (Show more)
 */
export function Block({ stats, gm = false, compact = false, title, className, part }) {
  if (!isBlock(stats)) return null;
  const lines = stats.block;
  const heading = lines.find((l) => l.type === "heading");
  const name = heading?.text || title || "";
  const headingShown = heading && gm ? lineShown(stats, heading) : true;
  if (part === "glance") {
    const traits = lines.filter((l) => l.type === "traits" && (l.items ?? []).length);
    if (!heading?.level && !traits.length) return null;
    const hidden = gm && !headingShown;
    return (
      <section className={cx("sb sb--compact sb--glance", className)} aria-label={name ? `Stat block: ${name}` : "Stat block"}>
        {(heading?.level || traits.length > 0) && (
          <div className={cx("sb__glance", hidden && "gmline")}>
            {heading?.level && <span className="sb__lvl">{heading.level}</span>}
            {traits.map((l, i) =>
              l.items.map((t) => (
                <span key={`${i}-${t}`} className="sb__trait">
                  {t}
                </span>
              )),
            )}
            {gm && heading?.level && <Mark shown={headingShown} />}
          </div>
        )}
      </section>
    );
  }
  const drawn = part === "rest" ? lines.filter((l) => !isGlance(l)) : lines;
  return (
    <section
      className={cx("sb", compact && "sb--compact", part === "rest" && "sb--rest", className)}
      aria-label={name ? `Stat block: ${name}${part === "rest" ? ", the rest" : ""}` : "Stat block"}
    >
      {part !== "rest" && (name || heading?.level) && (
        <div className={cx("sb__bar", gm && heading && !headingShown && "gmline")}>
          <span className="sb__name">{name}</span>
          <span className="sb__end">
            {heading?.level && <span className="sb__lvl">{heading.level}</span>}
            {gm && heading && <Mark shown={headingShown} />}
          </span>
        </div>
      )}
      {drawn.map((line, i) => (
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
        <span className="sb__gmtag">
          <Icon name="gm-only" />
        </span>{" "}
        {GM_ONLY_UNTIL_SHOWN}
      </span>
      <span>
        <Icon name="good" /> {THE_PARTY_MAY_SEE}
      </span>
    </div>
  );
}
