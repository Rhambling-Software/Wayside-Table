/**
 * The sheet's pieces, one per kind of field (lane 11 PR 9, #737). Each one
 * draws what the definition says a field is and what the server says it holds;
 * none computes anything (`model.js` says which things are looked up).
 *
 * No roll buttons anywhere (D85). The hot half's controls (−/+ on hit
 * points, a track's boxes, temp, Refocus) are drawn only when the page passes
 * `hot` — a reader who may change it at the table (PR 11); without it the
 * piece draws the figure and leaves the buttons out.
 */

import { Chip, Derivation, RankPips, Resource, Track } from "../../ui/index.js";
import { WikiText } from "../../wiki/WikiText.jsx";
import { Cost } from "./cost.jsx";
import { LockedChip, RankControl, ValueControl, isEditable } from "./EditFields.jsx";
import { QuickRest, TempInput } from "./HotBits.jsx";
import { stepsFor } from "./hot.js";
import {
  bulkText,
  capitalise,
  derivationProps,
  isSignedSpec,
  plain,
  rowName,
  signed,
  traitText,
} from "./model.js";

/* ── Small things ─────────────────────────────────────────────────────────── */

/** A number as this field prints it: "+12" for a bonus, "23" for a total. */
export const figure = (path, spec, raw) =>
  typeof raw === "number" ? (isSignedSpec(path, spec) ? signed(raw) : plain(raw)) : raw;

/** A field's value as a line of words, or null when there is nothing to say. */
export function words(spec, raw) {
  if (raw === null || raw === undefined || raw === "" || raw === false) return null;
  if (Array.isArray(raw)) return raw.length ? raw.map((v) => (typeof v === "object" ? rowName(v) : String(v))).join(", ") : null;
  if (typeof raw === "object") return null;
  if (typeof raw === "number") return `${plain(raw)}${spec?.unit ? ` ${spec.unit}` : ""}`;
  return spec?.choiceLabels?.[raw] ?? String(raw);
}

const DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });
const REASON = { removed: "removed", disabled: "turned off", missing: "not found" };

/** "Tidal Press pack, removed 14 Sep": where a gone row came from, and when it went. */
export function goneText(gone) {
  const when = gone.when ? DATE.format(new Date(gone.when)) : null;
  const what = `${REASON[gone.reason] ?? gone.reason ?? "gone"}${when && when !== "Invalid Date" ? ` ${when}` : ""}`;
  return gone.pack_name ? `${gone.pack_name}, ${what}` : what;
}

export function GoneChip() {
  return (
    <Chip kind="warn" icon="warning">
      no longer in the loaded content
    </Chip>
  );
}

/* ── Numbers: a computed value, once, with its terms beneath ──────────────── */

/** A rank: pips to read, or pips to press when the sheet is being edited. */
function RankBit({ model, rankPath, rank, ed }) {
  if (!ed) return <RankPips value={rank.value} scale={rank.scale} />;
  return (
    <RankControl
      label={model.label(rankPath)}
      value={rank.value}
      scale={rank.scale}
      readOnly={ed.isLocked(rankPath)}
      onChange={(v) => ed.edit(rankPath, v)}
    />
  );
}

export function Stat({ model, path, ed = null }) {
  const spec = model.spec(path);
  const raw = model.value(path);
  if (raw === undefined || raw === null || typeof raw === "object") return null;
  const d = derivationProps(model.derivation(path));
  const rankPath = model.rankSibling(path);
  const rank = rankPath ? model.rankOf(rankPath) : null;
  return (
    <div className="stat">
      <span>
        {spec.label}
        {rank && <RankBit model={model} rankPath={rankPath} rank={rank} ed={ed} />}
      </span>
      <Derivation
        total={figure(path, spec, raw)}
        terms={d?.terms}
        modifiers={d?.modifiers}
        override={d?.override}
      />
    </div>
  );
}

/* ── The hot half: hit points, hero points, dying, focus ──────────────────── */

const scalarOf = (r, ...keys) => {
  if (r === null || r === undefined) return undefined;
  if (typeof r !== "object") return r;
  for (const k of keys) if (r[k] !== undefined) return r[k];
  return undefined;
};

/** A small pool with nothing to work out and no rest of its own: drawn as dots (Hero Points). */
export function isDotPool(model, path) {
  const spec = model.spec(path);
  const max = model.value(`${path}.max`) ?? spec?.max;
  const raw = model.resources[path];
  const temp = raw && typeof raw === "object" && "temp" in raw ? raw.temp : undefined;
  const d = derivationProps(model.derivation(`${path}.max`));
  const reset = Array.isArray(spec?.reset) ? spec.reset[0] : spec?.reset;
  return typeof max === "number" && !d?.terms.length && !reset && max <= 6 && temp === undefined;
}

/** A pool or track the GM locked, for a reader the lock stops: shown, not pressable. */
const lockedFor = (hot, path) => Boolean(hot?.isLocked?.(path));

export function ResourceLine({ model, path, hot = null, bare = false }) {
  const spec = model.spec(path);
  const max = model.value(`${path}.max`) ?? spec.max;
  if (typeof max !== "number") return null;
  const raw = model.resources[path];
  // Never spent: a resource starts full (the server's own default).
  const current = scalarOf(raw, "current", "value") ?? max;
  const temp = raw && typeof raw === "object" && "temp" in raw ? raw.temp : undefined;
  const locked = lockedFor(hot, path);
  // A small pool with nothing to work out and no rest of its own is a row of
  // dots (Hero Points); anything else is a number to read.
  if (isDotPool(model, path)) {
    return (
      <span className="cs__pips">
        {/* The label and its pips never part; the lock chip may take a line of its own. */}
        <span className="cs__pipsunit">
          <span className="rem">{spec.label}</span>
          <Track
            value={current}
            size={max}
            label={spec.label}
            disabled={locked}
            onChange={hot ? (n) => hot.apply([{ path, op: "set", value: n }]) : undefined}
          />
        </span>
        {locked && <LockedChip />}
      </span>
    );
  }
  // Hit points take a temporary pool; the table sets it here.
  const tempy = temp !== undefined || path === "hp";
  return (
    <div className="cs__res">
      {/* The card's own title already says "Hit points": the label is for a screen reader then. */}
      <span className={bare ? "sr-only" : "rem"}>{spec.label}</span>
      <div className="cs__resrow">
        <Resource
          current={current}
          max={max}
          temp={hot ? undefined : temp}
          label={spec.label}
          steps={stepsFor(max)}
          busy={hot?.busy}
          disabled={locked}
          onChange={hot ? (_next, step) => hot.apply([{ path, op: "add", value: step }]) : undefined}
          onFull={hot && path === "hp" ? (full) => hot.apply([{ path, op: "set", value: full }]) : undefined}
        />
        {hot && tempy && <TempInput path={path} label={spec.label} value={temp ?? 0} hot={hot} disabled={locked} />}
        {hot && !locked && <QuickRest model={model} path={path} hot={hot} current={current} max={max} />}
        {locked && <LockedChip />}
      </div>
      {/* No "how it's worked out" line under a pool (owner, 2026-12-10, #1513). */}
    </div>
  );
}

export function TrackLine({ model, path, hot = null }) {
  const spec = model.spec(path);
  const raw = model.resources[path];
  const value = scalarOf(raw, "value", "current") ?? 0;
  const locked = lockedFor(hot, path);
  return (
    <span className="cs__pips">
      <span className="cs__pipsunit">
        <span className="rem">{spec.label}</span>
        <Track
          value={value}
          size={spec.size}
          label={spec.label}
          disabled={locked}
          onChange={hot ? (n) => hot.apply([{ path, op: "set", value: n }]) : undefined}
        />
      </span>
      {locked && <LockedChip />}
    </span>
  );
}

export function RankLine({ model, path, ed = null }) {
  const rank = model.rankOf(path);
  if (!rank) return null;
  return (
    <div className="row-wrap">
      <span className="rem">{model.spec(path).label}</span>
      <RankBit model={model} rankPath={path} rank={rank} ed={ed} />
    </div>
  );
}

/* ── Abilities: a score, a modifier and a save each ───────────────────────── */

/** The one number of an ability a person types, in the cell that draws it. */
function AbilityInput({ model, prefix, c, ed }) {
  const path = `${prefix}.${c.k}.${c.source}`;
  return (
    <ValueControl
      spec={model.spec(path)}
      path={path}
      value={model.value(path)}
      label={`${c.full} ${c.source === "mod" ? "modifier" : "score"}`}
      readOnly={ed.isLocked(path)}
      scales={model.definition?.scales}
      ed={ed}
      onChange={(v) => ed.edit(path, v)}
    />
  );
}

export function AbilitiesGrid({ model, prefix, keys, ed = null }) {
  const params = model.definition?.repeat?.[prefix]?.params ?? {};
  const labels = model.definition?.repeat?.[prefix]?.labels ?? {};
  const cells = keys
    .map((k) => {
      const at = (last) => model.value(`${prefix}.${k}.${last}`);
      const mod = at("mod");
      const score = at("score");
      if ((mod === undefined || mod === null) && (score === undefined || score === null)) return null;
      const short = params[k]?.short ?? capitalise(k);
      return {
        k,
        short,
        full: labels[k] ?? short,
        mod,
        score,
        save: at("save"),
        proficient: at("save_prof") === true,
        // What a person types: the score where there is one, else the modifier.
        source: ["score", "mod"].find((last) => isEditable(model.spec(`${prefix}.${k}.${last}`))) ?? null,
      };
    })
    .filter(Boolean);
  if (!cells.length) return null;
  return (
    <div className="abil">
      {cells.map((c) => (
        <div key={c.k} role="group" aria-label={c.full}>
          <small>{c.short}</small>
          {ed && c.source === "mod" ? (
            <AbilityInput model={model} prefix={prefix} c={c} ed={ed} />
          ) : (
            <b>{typeof c.mod === "number" ? signed(c.mod) : plain(c.score)}</b>
          )}
          {ed && c.source === "score" ? (
            <AbilityInput model={model} prefix={prefix} c={c} ed={ed} />
          ) : (
            typeof c.mod === "number" && typeof c.score === "number" && (
            <span className="sc">
              <span className="sr-only">score </span>
              {c.score}
            </span>
            )
          )}
          {typeof c.save === "number" && (
            <small>
              save {signed(c.save)}
              {c.proficient && (
                <>
                  <span aria-hidden="true"> {"●"}</span>
                  <span className="sr-only">, proficient</span>
                </>
              )}
            </small>
          )}
        </div>
      ))}
    </div>
  );
}

/* ── Skills: a name, its rank, its bonus ──────────────────────────────────── */

export function SkillList({ model, paths, extras = [], ed = null }) {
  const items = paths
    .map((p) => ({ p, raw: model.value(p) }))
    .filter((i) => typeof i.raw === "number");
  const lores = extras.flatMap((path) =>
    (model.value(path) ?? []).map((row, i) => ({ path, row, i })),
  );
  if (!items.length && !lores.length) return null;
  return (
    <ul className="skl skl--wide">
      {items.map(({ p, raw }) => {
        const spec = model.spec(p);
        const rankPath = model.rankSibling(p);
        const rank = rankPath ? model.rankOf(rankPath) : null;
        const penalised = (Array.isArray(spec.selectors) ? spec.selectors : []).includes("armor_check");
        return (
          <li key={p}>
            <span className="n">
              {spec.label}
              {rank && <RankBit model={model} rankPath={rankPath} rank={rank} ed={ed} />}
            </span>
            <span>
              {figure(p, spec, raw)}
              {penalised && (
                <>
                  {" "}
                  <span className="rem" role="img" aria-label="armor check penalty applies" title="armor check penalty applies">
                    a
                  </span>
                </>
              )}
            </span>
          </li>
        );
      })}
      {lores.map(({ path, row, i }) => (
        <li key={`${path}-${i}`}>
          <span className="n">{row.name}</span>
          <span>{typeof row.value === "number" ? signed(row.value) : row.value}</span>
        </li>
      ))}
    </ul>
  );
}

/* ── Rows the sheet's owner typed: the generic sheet's, and 5e's lists ────── */

const keysOf = (spec) => Object.keys(spec.row ?? {});
const sameKeys = (spec, want) => {
  const have = keysOf(spec);
  return want.every((k) => have.includes(k)) && have.length <= want.length + 1;
};

export function RowsTable({ model, path, rows: only = undefined }) {
  const spec = model.spec(path);
  // `rows`: a block's own share of the list (Species Traits of the features).
  const rows = only ?? model.value(path);
  if (!Array.isArray(rows) || !rows.length) return null;
  const label = spec.label;

  if (sameKeys(spec, ["label", "current", "max"])) {
    return (
      <table className="tbl cs__tbl" aria-label={label}>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <th scope="row">{r.label}</th>
              <td>
                <Resource current={r.current ?? 0} max={r.max ?? 0} label={r.label} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  if (sameKeys(spec, ["label", "size", "filled"])) {
    return (
      <table className="tbl cs__tbl" aria-label={label}>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <th scope="row">{r.label}</th>
              <td>
                <Track value={r.filled ?? 0} size={r.size ?? 4} label={r.label} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  if (sameKeys(spec, ["label", "value"])) {
    return (
      <table className="tbl cs__tbl" aria-label={label}>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <th scope="row">{r.label}</th>
              <td>{r.value}</td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  if (sameKeys(spec, ["label", "formula"])) {
    return (
      <ul className="skl" aria-label={label}>
        {rows.map((r, i) => (
          <li key={i}>
            <span className="n">{r.label}</span>
            <code>{r.formula}</code>
          </li>
        ))}
      </ul>
    );
  }
  if (sameKeys(spec, ["name", "qty"])) {
    return (
      <table className="tbl cs__tbl" aria-label={label}>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <th scope="row">
                {r.name}
                {r.notes ? <div className="rem">{r.notes}</div> : null}
              </th>
              <td>{r.qty}</td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  const columns = Object.entries(spec.row ?? {});
  return (
    // Wider than a phone (a creature's strikes): the region scrolls, not the card.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className="scroll-x" tabIndex={0} role="region" aria-label={label}>
      <table className="tbl cs__tbl" aria-label={label}>
        <thead>
          <tr>
            {columns.map(([k, c]) => (
              <th key={k} scope="col">
                {c.label ?? k}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {columns.map(([k, c]) => (
                <td key={k}>{cellText(k, c, r?.[k])}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** A cell as the sheet prints it elsewhere: a cost as its glyph, a choice as its word, a modifier signed. */
function cellText(key, colSpec, raw) {
  if (raw === true) return "yes";
  if (raw === false || raw === null || raw === undefined) return "";
  if (key === "cost") return <Cost cost={raw} />;
  if (Array.isArray(raw)) return raw.map(traitText).join(", ");
  if (typeof raw === "number") return isSignedSpec(key, colSpec) ? signed(raw) : plain(raw);
  if (colSpec?.type === "enum") return capitalise(String(raw).replace(/_/g, " "));
  return String(raw);
}

/* ── Rows the sheet works out: strikes, attacks ───────────────────────────── */

const HIDDEN_COLUMNS = new Set(["kind", "map2", "map3"]);

/** The pack a derived row's item came from, by its name among the inventory. */
function fromOf(model, row) {
  const found = model.entries.find((e) => rowName(e) === row.name && e.ref);
  return found?.gone ? goneText(found.gone) : (found?.ref?.pack_name ?? "");
}

export function DerivedTable({ model, path, withFrom = false, rows: only = undefined }) {
  const spec = model.spec(path);
  // `rows`: a block's own share of the list (Free Actions and Reactions).
  const rows = only ?? model.value(path);
  if (!Array.isArray(rows) || !rows.length) return null;
  const columns = Object.entries(spec.columns ?? {}).filter(([k]) => !HIDDEN_COLUMNS.has(k));
  const from = withFrom ? rows.map((r) => fromOf(model, r)) : [];
  const showFrom = from.some(Boolean);
  return (
    // A table that scrolls sideways is a region a keyboard can reach and scroll (axe: scrollable-region-focusable).
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className="scroll-x" tabIndex={0} role="region" aria-label={spec.label}>
      <table className="tbl cs__tbl" aria-label={spec.label}>
        <thead>
          <tr>
            {columns.map(([k, c]) => (
              <th key={k} scope="col">
                {c.label ?? capitalise(k.replace(/_/g, " "))}
              </th>
            ))}
            {showFrom && <th scope="col">From</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {columns.map(([k, c], ci) => (
                <td key={k}>{derivedCell(model, path, i, k, c, row[k], ci === 0)}</td>
              ))}
              {showFrom && <td className="from">{from[i]}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function derivedCell(model, path, i, key, col, raw, first) {
  if (raw === null || raw === undefined) return null;
  if (key === "cost") return <Cost cost={raw} />;
  if (Array.isArray(raw)) return raw.map(traitText).join(", ");
  if (typeof raw !== "number") return first ? <b>{String(raw)}</b> : String(raw);
  const total = isSignedSpec(key, col) ? signed(raw) : plain(raw);
  const d = derivationProps(model.derivation(`${path}[${i}].${key}`));
  if (!d || (!d.terms.length && !d.modifiers.length)) return total;
  return <Derivation className="der--cell" total={total} terms={d.terms} modifiers={d.modifiers} override={d.override} />;
}

/** "Armor: leather armor +1, Dex cap +4." for the armor a character wears. */
export function ArmorLine({ model, path }) {
  const rows = model.value(path);
  if (!Array.isArray(rows) || !rows.length) return null;
  return (
    <p className="rem">
      {rows
        .map((r) => {
          const bits = [`${r.name}${typeof r.item === "number" && r.item > 0 ? ` +${r.item}` : ""}`];
          if (typeof r.dex_cap === "number") bits.push(`Dex cap +${r.dex_cap}`);
          return bits.join(", ");
        })
        .join("; ")}
      .
    </p>
  );
}

/* ── Actions: cost and full text, and no buttons (D209, D85) ──────────────── */

const FROM = {
  "actions_from.feats": (r) =>
    `${(r.traits ?? []).filter((t) => t !== "general").map(capitalise).join(" ") || "General"} feat${r.level ? `, level ${r.level}` : ""}`,
  "actions_from.features": (r) => `Class feature${r.level ? `, level ${r.level}` : ""}`,
  "actions_from.items": (r) => `Inventory${typeof r.qty === "number" ? `, ${r.qty} left` : ""}`,
};

export function ActionsTable({ model, paths, keep = {}, label = "Actions" }) {
  const rows = paths.flatMap((path) => {
    const list = model.value(path);
    if (!Array.isArray(list)) return [];
    const from = FROM[path] ?? (() => "");
    // `keep`: a block's own share of the list (Free Actions and Reactions).
    return list.filter((r) => !keep[path] || keep[path](r)).map((r) => ({ ...r, from: from(r) }));
  });
  if (!rows.length) return null;
  return (
    // A table that scrolls sideways is a region a keyboard can reach and scroll (axe: scrollable-region-focusable).
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className="scroll-x" tabIndex={0} role="region" aria-label={label}>
      <table className="tbl cs__tbl" aria-label={label}>
        <thead>
          <tr>
            <th scope="col">Action</th>
            <th scope="col">Cost</th>
            <th scope="col">What it does</th>
            <th scope="col">From</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <td>
                <b>{r.name}</b>
              </td>
              <td>
                <Cost cost={r.cost} />
              </td>
              <td>{r.text}</td>
              <td className="from">{r.from}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function BasicActions({ actions }) {
  return (
    <table className="tbl cs__tbl" aria-label="Basic actions">
      <tbody>
        {actions.map((a) => (
          <tr key={a.name}>
            <td>
              <b>{a.name}</b>
            </td>
            <td>
              <Cost cost={a.cost} />
            </td>
            <td>{a.text}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/* ── Entries: rows that came from the loaded content ──────────────────────── */

export const fieldOf = (row, key) => (row.fields && key in row.fields ? row.fields[key] : row.entry?.fields?.[key]);

export function InventoryTable({ model, rows, kind, label = null }) {
  const rowSpec = model.definition?.entries?.[kind]?.row ?? {};
  const keys = Object.keys(rowSpec);
  const enums = keys.filter((k) => rowSpec[k].type === "enum");
  const flags = keys.filter((k) => rowSpec[k].type === "bool");
  const hasQty = keys.includes("qty");
  const bulky = rows.some((r) => r.entry?.fields?.bulk !== undefined && r.entry?.fields?.bulk !== null);
  const heavy = !bulky && rows.some((r) => typeof r.entry?.fields?.weight_lb === "number");
  const showFrom = rows.some((r) => r.gone);
  return (
    // A table that scrolls sideways is a region a keyboard can reach and scroll (axe: scrollable-region-focusable).
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className="scroll-x" tabIndex={0} role="region" aria-label={label ?? model.label(rows[0]?.field ?? "inventory")}>
      <table className="tbl cs__tbl" aria-label={label ?? model.label(rows[0]?.field ?? "inventory")}>
        <thead>
          <tr>
            <th scope="col">Item</th>
            {hasQty && <th scope="col">Qty</th>}
            {enums.map((k) => (
              <th key={k} scope="col">
                {rowSpec[k].label ?? k}
              </th>
            ))}
            {bulky && <th scope="col">Bulk</th>}
            {heavy && <th scope="col">Weight</th>}
            {showFrom && <th scope="col">From</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const on = flags.filter((k) => r.fields?.[k] === true).map((k) => (rowSpec[k].label ?? k).toLowerCase());
            return (
              <tr key={r.id} className={r.gone ? "gone" : undefined}>
                <td>
                  <b>{rowName(r)}</b>
                  {r.gone && (
                    <>
                      {" "}
                      <GoneChip />
                    </>
                  )}
                  {!enums.length && on.length > 0 && <span className="rem"> {on.join(" · ")}</span>}
                  {r.fields?.notes ? <div className="rem">{r.fields.notes}</div> : null}
                </td>
                {hasQty && <td>{r.fields?.qty ?? 1}</td>}
                {enums.map((k, i) => (
                  <td key={k}>
                    {r.fields?.[k] ?? ""}
                    {i === enums.length - 1 && on.length > 0 ? ` · ${on.join(" · ")}` : ""}
                  </td>
                ))}
                {bulky && <td>{bulkText(r.entry?.fields?.bulk)}</td>}
                {heavy && <td>{plain(r.entry?.fields?.weight_lb ?? 0)}</td>}
                {showFrom && <td className="from">{r.gone ? goneText(r.gone) : (r.ref?.pack_name ?? "")}</td>}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** Feats by the level they were taken at, each with the slot it filled. */
export function FeatsByLevel({ rows }) {
  const byLevel = new Map();
  for (const r of rows) {
    const level = fieldOf(r, "level") ?? 0;
    if (!byLevel.has(level)) byLevel.set(level, []);
    byLevel.get(level).push(r);
  }
  const levels = [...byLevel.keys()].sort((a, b) => a - b);
  return (
    <table className="tbl cs__tbl" aria-label="Feats by level">
      <tbody>
        {levels.map((level) => (
          <tr key={level}>
            <th scope="row">{level || ""}</th>
            <td>
              {byLevel.get(level).map((r, i) => (
                <span key={r.id}>
                  {i > 0 ? " · " : ""}
                  {rowName(r)}
                  {r.gone && (
                    <>
                      {" "}
                      <GoneChip />
                    </>
                  )}
                  {fieldOf(r, "slot") ? <span className="rem"> {fieldOf(r, "slot")}</span> : null}
                </span>
              ))}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** A plain list of what a sheet has taken: feats with no level, 5e's cantrips. */
export function NameList({ rows, note }) {
  return (
    <ul className="skl">
      {rows.map((r) => (
        <li key={r.id}>
          <span className="n">
            {rowName(r)}
            {r.gone && (
              <>
                {" "}
                <GoneChip />
              </>
            )}
          </span>
          <span className="rem">{note ? note(r) : ""}</span>
        </li>
      ))}
    </ul>
  );
}

/** The rank a spell is cast at: the row's, else the pack's. */
export function spellRank(row) {
  const v = fieldOf(row, "rank") ?? fieldOf(row, "level") ?? row.entry?.level ?? row.snapshot?.level;
  return typeof v === "number" ? v : null;
}

/**
 * What a spell's row says beside its name: that it is spent, or — only where
 * the list holds some that are prepared and some that are not — that it is
 * prepared. A list of all-prepared spells (a Pathfinder prepared caster's) says
 * nothing of it, because it would say it of every row.
 */
export const spellNotes = (rows) => {
  const on = (r) => r.fields?.prepared === true;
  const mixed = rows.some(on) && rows.some((r) => !on(r));
  return (r) => (r.fields?.expended ? "expended" : mixed && on(r) ? "prepared" : "");
};

/**
 * A Pathfinder prepared caster (#1514, owner's choice): a rank's slots are the
 * spells prepared in it, and a slot is spent when its spell is expended. The
 * rank's own counter is not used for them, so the two can never disagree.
 */
export const preparedCaster = (model) => model.value("spellcasting.type") === "prepared" && model.specs.has("slots.1.left");

/** The prepared spells of one rank as slots: `{left, max, rows}`, or null when none are prepared. */
export function preparedSlot(model, rank) {
  const rows = model.entriesOf("spells").filter((r) => spellRank(r) === rank && r.fields?.prepared === true);
  if (!rows.length) return null;
  return { left: rows.filter((r) => r.fields?.expended !== true).length, max: rows.length, rows };
}

/** "1 of 2 slots left" for one rank, when the sheet keeps slots for it. */
export function slotHint(slot) {
  if (!slot) return null;
  return `${slot.left} of ${slot.max} slot${slot.max === 1 ? "" : "s"} left`;
}

/* ── Prose: what the page says, read from the page ────────────────────────── */

export function Prose({ label, text }) {
  if (!text) return null;
  return (
    <div className="cs__prose">
      {label && <b>{label}.</b>}
      <WikiText text={text} resolveLink={() => null} />
    </div>
  );
}
