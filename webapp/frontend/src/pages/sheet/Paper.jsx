/**
 * The printed sheet's own shapes on a paper page (#1513): a group whose
 * `style` is one of these is drawn as the system's character sheet draws that
 * box, without its artwork. The owner laid every page out on the design
 * canvas against the official sheets; these are its boxes.
 *
 *   banner   each value on a line, its label under it (name, class, species…)
 *   oval     values stacked in a rounded frame (Level over XP)
 *   shield   the first figure inside a shield; an equipped shield's toggle
 *   pool     a resource as Current, Temp and Max (hit points); Spent and Max
 *            for one that is spent (hit dice)
 *   ability  a modifier in a circle with its score in a tab, then the save
 *            and skills as rows, each with its proficiency circle
 *   ruled    text on ruled lines
 *   toggle   one bool, a box to tick (Heroic Inspiration)
 *   checks   a tags field's fixed choices, each a diamond with its name
 *
 * Nothing here works anything out: every figure is the server's. What may be
 * changed at the table is changed through `hot`, exactly as elsewhere.
 */

import { useEffect, useId, useRef, useState } from "react";
import { Track, cx } from "../../ui/index.js";
import { markOfBool, markOfRank, profPathOf, termsText } from "./Compact.jsx";
import { figure, words } from "./Fields.jsx";
import { rowName } from "./model.js";

export const PAPER_STYLES = new Set(["banner", "oval", "shield", "pool", "ability", "ruled", "toggle", "checks"]);

/** Styles that print no title of their own: the boxes name themselves. */
const UNTITLED = new Set(["banner", "oval", "toggle"]);

export const paperTitled = (style) => !UNTITLED.has(style);

/* ── What a path says ─────────────────────────────────────────────────────── */

/** The paths a group's atoms name, each with the block's own label if it has one. */
function itemsOf(model, atoms) {
  const out = [];
  for (const a of atoms) {
    if (a.t === "field") out.push({ path: a.path, label: a.label, layout: a.layout });
    else if (a.t === "glob") for (const p of a.paths) out.push({ path: p });
  }
  return out.filter(({ path }) => model.spec(path) && !model.absent.has(path) && !model.withheld.has(path));
}

/** A path's value as the sheet writes it: a name, a figure, a word, or "". */
export function textOf(model, path) {
  const spec = model.spec(path);
  if (!spec) return "";
  if (spec.type === "entries") return model.entriesOf(path).map(rowName).join(", ");
  if (spec.type === "resource") {
    const raw = model.resources[path];
    const max = model.value(`${path}.max`) ?? spec.max;
    const cur = raw && typeof raw === "object" ? (raw.current ?? raw.value) : raw;
    return cur ?? max ?? "";
  }
  const raw = model.value(path);
  if (typeof raw === "number") return `${figure(path, spec, raw)}${spec.unit ? ` ${spec.unit}` : ""}`;
  return words(spec, raw) ?? "";
}

const labelOf = (model, item) => item.label ?? model.spec(item.path)?.label ?? "";

/** A figure, with what it is made of behind it when the server says (IS-404). */
function Figure({ model, path, label, className }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const value = textOf(model, path) || "\u2014";
  const { text, override } = termsText(model, path);
  if (!text && !override) return <span className={className}>{value}</span>;
  return (
    <>
      <button type="button" className={cx(className, "pp-fig--btn")} aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        {value}
        <span className="sr-only"> {label}, how it&rsquo;s worked out</span>
      </button>
      {open && (
        <span className="pp-terms" id={id}>
          {text}
          {override ? <span className="cmp__override"> {override}</span> : null}
        </span>
      )}
    </>
  );
}

/* ── The shapes ───────────────────────────────────────────────────────────── */

function Banner({ model, items, columns }) {
  return (
    <div className="pp-banner" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
      {items.map((it) => (
        <div key={it.path} className={cx("pp-cell", it.layout === "row" && "pp-cell--row")}>
          <span className="pp-ln">{textOf(model, it.path) || " "}</span>
          <span className="pp-lb">{labelOf(model, it)}</span>
        </div>
      ))}
    </div>
  );
}

function Oval({ model, items }) {
  return (
    <div className="pp-oval">
      {items.map((it, i) => (
        <div key={it.path} className={cx("pp-ovcell", i > 0 && "pp-ovcell--rule")}>
          <span className={i === 0 ? "pp-big" : "pp-mid"}>{textOf(model, it.path) || "—"}</span>
          <span className="pp-lb">{labelOf(model, it)}</span>
        </div>
      ))}
    </div>
  );
}

/** The inventory rows that are shields, for the Shield toggle under Armor Class. */
function shieldRows(model) {
  return model.entriesOf("inventory").filter((r) => {
    // The item's content: `entry.fields.armor` (an SRD shield's category is "shield").
    const armor = r?.entry?.fields?.armor ?? r?.entry?.armor ?? null;
    return armor?.category === "shield";
  });
}

function Shield({ model, items, title, hot }) {
  const [main, ...rest] = items;
  const shields = shieldRows(model);
  const shield = shields[0] ?? null;
  const on = shield ? Boolean(shield.fields?.equipped) : false;
  const bonusItem = rest.find((it) => it.path.endsWith(".shield"));
  const canToggle = Boolean(hot && shield && !hot.busy && shield.id != null);
  const toggle = () =>
    hot.apply([{ path: "inventory", row: String(shield.id), column: "equipped", op: "set", value: !on }]);
  return (
    <div className="pp-shield">
      <div className="pp-shield__frame">
        <span className="pp-shield__t">{title}</span>
        {main ? <Figure model={model} path={main.path} label={labelOf(model, main)} className="pp-big" /> : <span className="pp-big">—</span>}
      </div>
      {(shield || bonusItem) && (
        <div className="pp-shield__toggle">
          <span className="pp-lb">{bonusItem ? labelOf(model, bonusItem) : "Shield"}</span>
          {canToggle ? (
            <button
              type="button"
              className={cx("pp-dia", on && "pp-dia--on")}
              aria-pressed={on}
              aria-label={`${shield ? rowName(shield) : "Shield"} equipped`}
              onClick={toggle}
            />
          ) : (
            <span className={cx("pp-dia", on && "pp-dia--on")} role="img" aria-label={on ? "Shield equipped" : "No shield equipped"} />
          )}
        </div>
      )}
    </div>
  );
}

/** Current, as a number a reader at the table may retype (no ± buttons). */
function CurrentInput({ path, value, max, hot, label }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const id = useId();
  const input = useRef(null);
  // The number becomes its input when pressed: the caret goes there at once.
  useEffect(() => {
    if (editing) input.current?.focus();
  }, [editing]);
  if (!hot) return <span className="pp-huge">{value ?? "—"}</span>;
  if (!editing) {
    return (
      <button
        type="button"
        className="pp-huge pp-huge--btn"
        disabled={hot.busy}
        onClick={() => {
          setDraft(String(value ?? ""));
          setEditing(true);
        }}
      >
        {value ?? "—"}
        <span className="sr-only"> {label}, change</span>
      </button>
    );
  }
  const commit = () => {
    const n = Number.parseInt(draft, 10);
    setEditing(false);
    if (Number.isFinite(n) && n !== value) {
      const v = Math.max(0, typeof max === "number" ? Math.min(n, max) : n);
      hot.apply([{ path, op: "set", value: v }]);
    }
  };
  return (
    <span className="pp-hugein">
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <input
        id={id}
        type="number"
        inputMode="numeric"
        min={0}
        max={typeof max === "number" ? max : undefined}
        value={draft}
        ref={input}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") commit();
          if (e.key === "Escape") setEditing(false);
        }}
      />
    </span>
  );
}

function TempInput({ path, temp, hot, label }) {
  const id = useId();
  if (!hot) return <span className="pp-ln">{temp ?? 0}</span>;
  return (
    <span className="pp-ln">
      <label htmlFor={id} className="sr-only">
        {label} temporary
      </label>
      <input
        id={id}
        className="pp-lnin"
        type="number"
        inputMode="numeric"
        min={0}
        defaultValue={temp ?? 0}
        key={temp ?? 0}
        disabled={hot.busy}
        onBlur={(e) => {
          const n = Number.parseInt(e.target.value, 10);
          if (Number.isFinite(n) && n !== (temp ?? 0)) hot.apply([{ path, op: "set", part: "temp", value: Math.max(0, n) }]);
        }}
      />
    </span>
  );
}

/**
 * A resource as the sheet prints it. Hit points: Current large, Temp and Max
 * beside it. A pool that is spent rather than lost (hit dice): Spent and Max.
 * No derivation and no step buttons (owner, 2026-12-10); a character linked
 * to Foundry takes its figures from Foundry, so it is not changed here.
 */
function Pool({ model, items, hot, linked }) {
  return (
    <div className="pp-pools">
      {items.map(({ path }) => {
        const spec = model.spec(path);
        if (spec?.type !== "resource") return null;
        const max = model.value(`${path}.max`) ?? spec.max;
        const raw = model.resources[path];
        const current = raw && typeof raw === "object" ? (raw.current ?? raw.value ?? max) : (raw ?? max);
        const temp = raw && typeof raw === "object" && "temp" in raw ? raw.temp : undefined;
        const h = linked ? null : hot;
        const label = spec.label;
        if (path === "hp" || temp !== undefined) {
          return (
            <div key={path} className="pp-pool">
              <div className="pp-pool__cur">
                <CurrentInput path={path} value={current} max={max} hot={h} label={label} />
                <span className="pp-lb">Current</span>
              </div>
              <div className="pp-pool__side">
                <div>
                  <TempInput path={path} temp={temp} hot={h} label={label} />
                  <span className="pp-lb">Temp</span>
                </div>
                <div>
                  <span className="pp-ln">{max ?? "—"}</span>
                  <span className="pp-lb">Max</span>
                </div>
              </div>
            </div>
          );
        }
        const spent = typeof max === "number" && typeof current === "number" ? max - current : null;
        const die = model.value("hit_die.name");
        return (
          <div key={path} className="pp-pool pp-pool--spent">
            <div>
              <span className="pp-ln">{spent ?? "—"}</span>
              <span className="pp-lb">Spent</span>
            </div>
            <div>
              <span className="pp-ln">
                {max ?? "—"}
                {path === "hit_dice" && typeof die === "string" ? ` ${die}` : ""}
              </span>
              <span className="pp-lb">Max</span>
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** The proficiency a row's figure carries, named as everywhere else on the sheet. */
function profOf(model, path) {
  const prof = profPathOf(model, path);
  if (!prof || model.absent.has(prof) || model.withheld.has(prof)) return null;
  const mark = model.spec(prof)?.type === "bool" ? markOfBool(model, prof) : markOfRank(model, prof);
  if (!mark) return null;
  return { level: mark.value, name: mark.name ?? (mark.value ? "Proficient" : "Not proficient") };
}

const isProfPath = (p) => /\.(prof|save_prof)$/.test(p);

function Ability({ model, items }) {
  const mod = items.find((it) => it.path.endsWith(".mod"));
  const score = items.find((it) => it.path.endsWith(".score"));
  const rows = items.filter((it) => it !== mod && it !== score && !isProfPath(it.path));
  return (
    <div className="pp-ability">
      {(mod || score) && (
        <div className="pp-ms">
          {mod && <span className="pp-ms__mod">{textOf(model, mod.path) || "—"}</span>}
          {score && <span className="pp-ms__score">{textOf(model, score.path) || "—"}</span>}
          <span className="pp-ms__l">
            {mod && <span>{labelOf(model, mod)}</span>}
            {score && <span>{labelOf(model, score)}</span>}
          </span>
        </div>
      )}
      {rows.length > 0 && (
        <ul className="pp-rows">
          {rows.map((it, i) => {
            const prof = profOf(model, it.path);
            const save = it.path.endsWith(".save");
            return (
              <li key={it.path} className={cx("pp-row", save && i === 0 && "pp-row--save")}>
                <span
                  className={cx("pp-ring", prof && prof.level >= 1 && "pp-ring--on", prof && prof.level >= 2 && "pp-ring--two")}
                  role="img"
                  aria-label={prof ? prof.name : "Not proficient"}
                />
                <span className="pp-sv">{textOf(model, it.path) || "—"}</span>
                <span className="pp-row__n">{labelOf(model, it)}</span>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function Ruled({ model, items }) {
  return (
    <div className="pp-ruled">
      {items.map((it) => {
        const spec = model.spec(it.path);
        if (spec?.type === "richtext") {
          const text = model.sheet.prose?.[spec.wiki_section];
          return text ? (
            <p key={it.path} className="pp-ruled__p">
              {text}
            </p>
          ) : null;
        }
        const t = textOf(model, it.path);
        return t ? (
          <p key={it.path} className="pp-ruled__p">
            {it.label || items.length > 1 ? <b>{labelOf(model, it)}: </b> : null}
            {t}
          </p>
        ) : null;
      })}
    </div>
  );
}

function Toggle({ model, items }) {
  return (
    <div className="pp-toggles">
      {items.map((it) => {
        const on = model.value(it.path) === true;
        return (
          <div key={it.path} className="pp-toggle">
            <span className="pp-toggle__t">{labelOf(model, it)}</span>
            <span className="pp-toggle__ring">
              <span className={cx("pp-toggle__box", on && "pp-toggle__box--on")} role="img" aria-label={on ? "Yes" : "No"} />
            </span>
          </div>
        );
      })}
    </div>
  );
}

function Checks({ model, items }) {
  return (
    <div className="pp-checks">
      {items.map((it) => {
        const spec = model.spec(it.path);
        const raw = model.value(it.path);
        const have = new Set(Array.isArray(raw) ? raw.map(String) : []);
        if (!Array.isArray(spec?.choices)) {
          return (
            <div key={it.path} className="pp-checkrow">
              <span className="pp-lb">{labelOf(model, it)}</span>
              <span className="pp-checkrow__v">{textOf(model, it.path) || "—"}</span>
            </div>
          );
        }
        return (
          <div key={it.path} className="pp-checkrow">
            <span className="pp-lb">{labelOf(model, it)}</span>
            {spec.choices.map((c) => (
              <span key={c} className="pp-check">
                <span className={cx("pp-dia", have.has(String(c)) && "pp-dia--on")} role="img" aria-label={have.has(String(c)) ? "Trained" : "Not trained"} />
                {spec.choiceLabels?.[c] ?? String(c).charAt(0).toUpperCase() + String(c).slice(1)}
              </span>
            ))}
          </div>
        );
      })}
    </div>
  );
}

/** Death saves and other small tracks inside a paper box: diamonds, not circles. */
export function PaperTrack({ model, path, hot }) {
  const spec = model.spec(path);
  const value = model.value(path) ?? 0;
  return (
    <span className="pp-track">
      <Track value={value} size={spec.size} label={spec.label} onChange={hot ? (n) => hot.apply([{ path, op: "set", value: n }]) : undefined} />
    </span>
  );
}

/**
 * The body of a paper-styled group: the shape, or null when the group's style
 * is not one of these. `ctx` is the page's; `atoms` the group's as the reader
 * may see them.
 */
export function paperBody(ctx, group, atoms, style) {
  const { model } = ctx;
  const items = itemsOf(model, atoms);
  switch (style) {
    case "banner":
      return <Banner model={model} items={items} columns={group.columns ?? 2} />;
    case "oval":
      return <Oval model={model} items={items} />;
    case "shield":
      return <Shield model={model} items={items} title={group.title} hot={ctx.hot} />;
    case "pool": {
      const pools = items.filter((it) => model.spec(it.path)?.type === "resource");
      const tracks = items.filter((it) => model.spec(it.path)?.type === "track");
      return (
        <>
          {pools.length > 0 && <Pool model={model} items={pools} hot={ctx.hot} linked={ctx.linked} />}
          {tracks.map((it) => (
            <div key={it.path} className="pp-trackrow">
              <PaperTrack model={model} path={it.path} hot={ctx.hot} />
              <span className="pp-lb">{labelOf(model, it)}</span>
            </div>
          ))}
        </>
      );
    }
    case "ability":
      return <Ability model={model} items={items} />;
    case "ruled":
      return <Ruled model={model} items={items} />;
    case "toggle":
      return <Toggle model={model} items={items} />;
    case "checks":
      return <Checks model={model} items={items} />;
    default:
      return null;
  }
}
