/**
 * A compact group on a "sheet" page (#1513): one tight row per figure, the
 * label on the left and the value on the right, as on the printed sheet. A
 * skill's (or save's) proficiency is the dot at the start of its own row, not
 * a row of its own. Where a figure has a derivation, the value is a button
 * that opens it beneath the row.
 */

import { useId, useState } from "react";
import { RankPips, cx } from "../../ui/index.js";
import { figure, words } from "./Fields.jsx";
import { derivationProps, rowName, signed } from "./model.js";
import { HEADER_FIELDS } from "./SheetBody.jsx";

const NOT_ROW = new Set(["resource", "track", "richtext", "rows", "derived_rows", "entries"]);

const capital = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);

/** A dot, filled when proficient (ringed for a second step), named for a screen reader. */
function ProfDot({ name, level }) {
  return <span className={cx("cmp__dot", level > 0 && "on", level > 1 && "x2")} role="img" aria-label={name} />;
}

/** The mark that starts a row: a dot for a short scale or a yes/no, the pips for a long scale. */
function Mark({ mark }) {
  if (!mark) return null;
  if (mark.long) return <RankPips value={mark.value} scale={mark.scale} />;
  return <ProfDot name={mark.name} level={mark.value} />;
}

export function markOfRank(model, path) {
  const rank = model.rankOf(path);
  if (!rank) return null;
  if (rank.scale.length > 3) return { long: true, value: rank.value, scale: rank.scale };
  const at = Math.min(rank.value, rank.scale.length - 1);
  return { value: at, name: at === 0 ? "Not proficient" : capital(rank.scale[at]) };
}

export function markOfBool(model, path) {
  const on = model.value(path) === true;
  return { value: on ? 1 : 0, name: on ? "Proficient" : "Not proficient" };
}

/** The proficiency field that belongs to a total: its rank sibling, or `<ability>.save_prof` for `<ability>.save`. */
export function profPathOf(model, path) {
  const rank = model.rankSibling(path);
  if (rank) return rank;
  if (path.endsWith(".save")) {
    const p = `${path}_prof`;
    if (model.spec(p)?.type === "bool") return p;
  }
  return null;
}

export function termsText(model, path) {
  const d = derivationProps(model.derivation(path));
  if (!d) return { text: "", override: undefined };
  const parts = [...d.terms, ...d.modifiers].map((t) => {
    const label = String(t.label ?? "").trim();
    const value = typeof t.value === "number" && t.value < 0 ? `−${Math.abs(t.value)}` : String(t.value);
    return label && label !== value ? `${label} ${value}` : value;
  });
  return { text: parts.join(" + "), override: d.override };
}

/**
 * The rows of a compact group, from the atoms it holds. Returns the list of
 * items the group draws: runs of rows are one list, and anything that is not a
 * figure (a table, a pool) is left to `fallback`.
 */
export function compactItems(ctx, atoms, skip, fallback, style = "compact", title = null) {
  const { model } = ctx;
  const paths = atoms.flatMap((a) => (a.t === "field" ? [a.path] : a.t === "glob" ? a.paths : []));
  const inGroup = new Set(paths);
  const hidden = new Set();
  for (const p of paths) {
    const prof = profPathOf(model, p);
    if (prof && inGroup.has(prof)) hidden.add(prof);
  }
  const both = paths.some((p) => p.endsWith(".score")) && paths.some((p) => p.endsWith(".mod"));
  const items = [];
  let rows = [];
  const flush = () => {
    if (rows.length) {
      const node = style === "box" || style === "boxes" ? <BoxList rows={rows} style={style} /> : <CompactList rows={rows} />;
      items.push({ t: "inline", key: `cmp-${rows[0].key}`, node, wide: style === "boxes" });
    }
    rows = [];
  };
  const rowOf = (p, labelled) => {
    const spec = model.spec(p);
    if (!spec || model.absent.has(p) || skip.has(p) || hidden.has(p)) return null;
    if (spec.type === "entries" && HEADER_FIELDS.has(p)) {
      // A banner's class or species is a name on a line, not a list.
      const names = model.entriesOf(p).map(rowName).join(", ");
      return { key: p, label: labelled ?? spec.label, mark: null, value: names || "\u2014" };
    }
    if (NOT_ROW.has(spec.type)) return undefined;
    const raw = model.value(p);
    const head = both && (p.endsWith(".score") || p.endsWith(".mod"));
    // An ability's modifier tile is named once, by its card ("Strength").
    const label = labelled ?? (head && p.endsWith(".mod") && title ? title : spec.label);
    if (spec.type === "rank") {
      const mark = markOfRank(model, p);
      return mark ? { key: p, label, mark, value: null } : null;
    }
    if (spec.type === "bool") return { key: p, label, mark: markOfBool(model, p), value: null };
    if (spec.type === "computed" && (raw === undefined || raw === null || typeof raw === "object")) return null;
    const prof = profPathOf(model, p);
    let mark = null;
    if (prof && !model.absent.has(prof) && !model.withheld.has(prof)) {
      mark = model.spec(prof).type === "bool" ? markOfBool(model, prof) : markOfRank(model, prof);
    }
    const text =
      typeof raw === "number" ? `${figure(p, spec, raw)}${spec.unit ? ` ${spec.unit}` : ""}` : words(spec, raw);
    return {
      key: p,
      label,
      mark,
      head,
      penalty: (Array.isArray(spec.selectors) ? spec.selectors : []).includes("armor_check"),
      value: text ?? "\u2014",
      terms: termsText(model, p),
    };
  };
  atoms.forEach((a, i) => {
    if (a.t === "text") {
      flush();
      items.push(...fallback(a, i));
      return;
    }
    const ps = a.t === "field" ? [a.path] : a.paths;
    for (const p of ps) {
      const spec = model.spec(p);
      if (spec?.type === "derived_rows" && Array.isArray(model.value(p)) && spec.columns && Object.keys(spec.columns).length === 2 && "name" in spec.columns && "value" in spec.columns) {
        for (const [n, r] of model.value(p).entries()) {
          rows.push({ key: `${p}-${n}`, label: r.name, mark: null, value: typeof r.value === "number" ? signed(r.value) : String(r.value ?? "—") });
        }
        continue;
      }
      const row = rowOf(p, a.t === "field" ? a.label : undefined);
      if (row === null) continue;
      if (row === undefined) {
        flush();
        items.push(...fallback({ t: "field", path: p }, i));
      } else rows.push(row);
    }
  });
  flush();
  // A box holding one figure named like the box ("Languages" in Languages)
  // says the name once, in its title.
  if (title && items.length === 1) {
    const only = items[0].node?.props?.rows;
    if (only?.length === 1 && String(only[0].label ?? "").trim().toLowerCase() === String(title).trim().toLowerCase()) {
      if (style === "compact") only[0].named = true;
    }
  }
  if (style === "compact" && both) return headTile(items);
  return items;
}

/**
 * A compact ability card (#1513): its modifier and score are one paper tile
 * at the top, named once by the card's title, the way both 5e sheets draw an
 * ability, instead of two rows repeating the ability's name.
 */
function headTile(items) {
  return items.flatMap((it) => {
    const rows = it.node?.type === CompactList ? it.node.props.rows : null;
    if (!rows) return [it];
    const head = rows.filter((r) => r.head);
    if (!head.some((r) => r.key.endsWith(".mod"))) return [it];
    const rest = rows.filter((r) => !r.head);
    const out = [{ t: "inline", key: `${it.key}-head`, node: <BoxList rows={head} style="box" /> }];
    if (rest.length) out.push({ ...it, node: <CompactList rows={rest} /> });
    return out;
  });
}

/**
 * Tiles drawn like a paper sheet's stat boxes (#1513): the value large, the
 * label small under it, a hairline border. A `<x>.mod` and `<x>.score` pair is
 * one tile: the modifier big and the score small in an oval beneath. The
 * derivation stays behind the value, as in the compact rows.
 */
function BoxList({ rows, style }) {
  const tiles = [];
  const used = new Set();
  const keys = new Set(rows.map((r) => r.key));
  for (const r of rows) {
    if (used.has(r.key)) continue;
    // A score whose modifier is here rides in the modifier's oval, wherever
    // the group lists it (score first or modifier first).
    if (r.key.endsWith(".score") && keys.has(`${r.key.slice(0, -6)}.mod`)) continue;
    used.add(r.key);
    let score = null;
    if (r.key.endsWith(".mod")) {
      score = rows.find((o) => o.key === `${r.key.slice(0, -4)}.score`) ?? null;
      if (score) used.add(score.key);
    }
    tiles.push({ row: r, score });
  }
  return (
    <div className={cx("bxs", style === "box" && "bxs--one")}>
      {tiles.map((t) => (
        <Box key={t.row.key} row={t.row} score={t.score} />
      ))}
    </div>
  );
}

function Box({ row, score }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const terms = row.terms?.text ?? "";
  const override = row.terms?.override;
  const canOpen = Boolean(terms || override);
  const value = row.value ?? "\u2014";
  // A word or a name ("Wren Test", "Medium") is written smaller than a figure,
  // and its box is wider, as on the paper banner.
  const texty = !/^[+\-\u2212]?\d/.test(String(value)) && value !== "\u2014";
  return (
    <div className={cx("bx", texty && "bx--text")} role="group" aria-label={row.label}>
      {canOpen ? (
        <button type="button" className="bx__v bx__v--btn" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
          {value}
          <span className="sr-only">
            {" "}
            {row.label}, how it&rsquo;s worked out
          </span>
        </button>
      ) : (
        <span className="bx__v">{value}</span>
      )}
      {score && (
        <span className="bx__oval">
          {score.value ?? "\u2014"}
          <span className="sr-only"> {score.label}</span>
        </span>
      )}
      <span className="bx__l" aria-hidden="true">
        {row.label}
      </span>
      {canOpen && open && (
        <span className="bx__terms" id={id}>
          {terms}
          {override ? <span className="cmp__override"> {override}</span> : null}
        </span>
      )}
    </div>
  );
}

function CompactList({ rows }) {
  const marked = rows.some((r) => r.mark);
  return (
    <ul className={cx("cmp", marked && "cmp--marked")}>
      {rows.map((r) => (
        <CompactRow key={r.key} row={r} />
      ))}
    </ul>
  );
}

function CompactRow({ row }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const terms = row.terms?.text ?? "";
  const override = row.terms?.override;
  const canOpen = Boolean(terms || override);
  return (
    <li className={cx("cmp__row", row.head && "cmp__row--head")}>
      <span className="cmp__mark">
        <Mark mark={row.mark} />
      </span>
      <span className={cx("cmp__n", row.named && "sr-only")}>
        {row.label}
        {row.penalty && (
          <>
            {" "}
            <span className="cmp__acp" role="img" aria-label="armor check penalty applies" title="armor check penalty applies">
              a
            </span>
          </>
        )}
      </span>
      {row.value !== null && row.value !== undefined && (
        canOpen ? (
          <button type="button" className="cmp__v cmp__v--btn" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
            {row.value}
            <span className="sr-only">
              {" "}
              {row.label}, how it&rsquo;s worked out
            </span>
          </button>
        ) : (
          <span className="cmp__v">{row.value}</span>
        )
      )}
      {canOpen && open && (
        <span className="cmp__terms" id={id}>
          {terms}
          {override ? <span className="cmp__override"> {override}</span> : null}
        </span>
      )}
    </li>
  );
}
