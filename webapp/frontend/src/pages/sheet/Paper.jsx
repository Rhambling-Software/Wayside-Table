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
 *   stats    the spellcasting ability, then each figure boxed with its label
 *   slots    each level's spell slots, a diamond per slot
 *   spells   cantrips and spells in one table, by level
 *   attune   a line per attunement slot, with the item in it
 *   levels   a block per spell level: its slots and its spells
 *
 * Nothing here works anything out: every figure is the server's. What may be
 * changed at the table is changed through `hot`, exactly as elsewhere.
 */

import { useEffect, useId, useRef, useState } from "react";
import { Track, cx } from "../../ui/index.js";
import { markOfBool, markOfRank, profPathOf, termsText } from "./Compact.jsx";
import { LockedChip } from "./EditFields.jsx";
import { fieldOf, figure, preparedCaster, preparedSlot, spellRank, words } from "./Fields.jsx";
import { rowName } from "./model.js";
import { WikiText } from "../../wiki/WikiText.jsx";
import { focusIfLost } from "../../utils/focusSoon.js";

export const PAPER_STYLES = new Set([
  "banner",
  "oval",
  "shield",
  "pool",
  "ability",
  "ruled",
  "toggle",
  "checks",
  "stats",
  "slots",
  "spells",
  "attune",
  "levels",
]);

/** Styles that print no title of their own: the boxes name themselves. */
const UNTITLED = new Set(["banner", "oval", "toggle", "shield"]);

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
  const w = words(spec, raw) ?? "";
  // An enum's code with no name of its own reads as a word ("primal" → "Primal").
  if (spec.type === "enum" && typeof raw === "string" && w === raw && /^[a-z_]+$/.test(raw)) {
    return (raw.charAt(0).toUpperCase() + raw.slice(1)).replace(/_/g, " ");
  }
  return w;
}

/** "martial_light, simple" → "Martial light, simple": a code read as words. */
const prettyTags = (text) =>
  String(text ?? "")
    .split(", ")
    .map((t) => t.replace(/_/g, " "))
    .map((t, i) => (i === 0 ? t.charAt(0).toUpperCase() + t.slice(1) : t))
    .join(", ");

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

function Banner({ model, items, columns, playedBy = null }) {
  return (
    <div className="pp-banner" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
      {items.map((it) => (
        <div key={it.path} className={cx("pp-cell", it.layout === "row" && "pp-cell--row")}>
          {/* Player Name: the sheet's own, else who plays the character here. */}
          <span className="pp-ln">{textOf(model, it.path) || (it.path === "player_name" ? playedBy : "") || "\u00a0"}</span>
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

/**
 * One change from a button on the paper. While another is on its way it does
 * nothing, and the button says so with `aria-disabled`: a disabled one would
 * drop the keyboard to the top of the page on every press (#1754).
 */
const press = (hot, op) => {
  if (!hot.busy) hot.apply([op]);
};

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
  const locked = Boolean(hot?.isLocked?.("inventory"));
  const canToggle = Boolean(hot && !locked && shield && shield.id != null);
  const toggle = () => press(hot, { path: "inventory", row: String(shield.id), column: "equipped", op: "set", value: !on });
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
              aria-disabled={hot.busy || undefined}
              onClick={toggle}
            />
          ) : (
            <span className={cx("pp-dia", on && "pp-dia--on")} role="img" aria-label={on ? "Shield equipped" : "No shield equipped"} />
          )}
          {locked && shield && <LockedChip />}
        </div>
      )}
    </div>
  );
}

/** Current, as a number a reader at the table may retype (no ± buttons). */
function CurrentInput({ path, value, max, hot, label, locked = false }) {
  const [editing, setEditing] = useState(false);
  // What was typed, or null while the box has only been opened: leaving it then
  // sends nothing, whatever the figure has become since (#1749).
  const [draft, setDraft] = useState(null);
  const id = useId();
  const input = useRef(null);
  const figureButton = useRef(null);
  // The number becomes its input when pressed: the caret goes there at once.
  useEffect(() => {
    if (editing) input.current?.focus();
  }, [editing]);
  if (!hot) return <span className="pp-huge">{value ?? "—"}</span>;
  if (!editing) {
    return (
      <button
        ref={figureButton}
        type="button"
        className="pp-huge pp-huge--btn"
        aria-disabled={locked || hot.busy || undefined}
        onClick={() => {
          // The GM's lock: the figure is drawn as it is, and nothing is sent.
          if (locked || hot.busy) return;
          setDraft(null);
          setEditing(true);
        }}
      >
        {value ?? "—"}
        <span className="sr-only"> {label}, change</span>
      </button>
    );
  }
  const commit = () => {
    setEditing(false);
    if (draft === null) return;
    const n = Number.parseInt(draft, 10);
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
        value={draft ?? String(value ?? "")}
        ref={input}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key !== "Enter" && e.key !== "Escape") return;
          if (e.key === "Enter") commit();
          else setEditing(false);
          // The box goes with the key; the figure it came from is back (#1754).
          focusIfLost(() => figureButton.current);
        }}
      />
    </span>
  );
}

function TempInput({ path, temp, hot, label, locked = false }) {
  const id = useId();
  if (!hot) return <span className="pp-ln">{temp ?? 0}</span>;
  return (
    <span className="pp-ln">
      <label htmlFor={id} className="sr-only">
        Temporary {String(label).toLowerCase()}
      </label>
      <input
        id={id}
        className="pp-lnin"
        type="number"
        inputMode="numeric"
        min={0}
        defaultValue={temp ?? 0}
        key={temp ?? 0}
        readOnly={locked || hot.busy}
        onBlur={(e) => {
          if (locked) return;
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
        const locked = Boolean(h?.isLocked?.(path));
        if (path === "hp" || temp !== undefined) {
          return (
            <div key={path} className="pp-pool">
              <div className="pp-pool__cur">
                <CurrentInput path={path} value={current} max={max} hot={h} label={label} locked={locked} />
                <span className="pp-lb">Current</span>
                {locked && <LockedChip />}
              </div>
              <div className="pp-pool__side">
                <div>
                  <TempInput path={path} temp={temp} hot={h} label={label} locked={locked} />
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
                {path === "hit_dice" && typeof die === "string" && /^d\d+$/.test(die) ? ` ${die}` : ""}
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
              <li key={it.path} className={cx("pp-row", save && i === 0 && (mod || score) && "pp-row--save")}>
                <span
                  className={cx("pp-ring", prof && prof.level >= 1 && "pp-ring--on", prof && prof.level >= 2 && "pp-ring--two")}
                  role={prof ? "img" : undefined}
                  aria-label={prof ? prof.name : undefined}
                  aria-hidden={prof ? undefined : true}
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
          if (!text && items.length < 2) return null;
          return (
            <div key={it.path} className="pp-ruled__p">
              {items.length > 1 ? <b>{labelOf(model, it)}. </b> : null}
              {text ? <WikiText text={text} resolveLink={() => null} /> : null}
            </div>
          );
        }
        const t = textOf(model, it.path);
        // In a box of several (Personality), an empty one keeps its line and
        // its label, as the printed sheet does.
        if (!t && items.length < 2) return null;
        return (
          <p key={it.path} className="pp-ruled__p">
            {items.length > 1 ? <b>{labelOf(model, it)}: </b> : null}
            {t}
          </p>
        );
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
        if (!Array.isArray(spec?.choices) || spec.choices.length > 6 || !spec.choices.every((c) => /^[a-z]+$/i.test(String(c)))) {
          return (
            <div key={it.path} className="pp-checkrow">
              <span className="pp-lb">{labelOf(model, it)}</span>
              <span className="pp-checkrow__v">{prettyTags(textOf(model, it.path)) || "—"}</span>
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
  const locked = Boolean(hot?.isLocked?.(path));
  return (
    <span className="pp-track">
      <Track
        value={value}
        size={spec.size}
        label={spec.label}
        disabled={locked}
        onChange={hot ? (n) => press(hot, { path, op: "set", value: n }) : undefined}
      />
      {locked && <LockedChip />}
    </span>
  );
}

/** The 2024 spellcasting block: the ability on a line, then each figure boxed beside its label. */
function Stats({ model, items }) {
  const [first, ...rest] = items;
  const firstSpec = first ? model.spec(first.path) : null;
  const lead = first && typeof model.value(first.path) !== "number" && firstSpec?.type !== "computed";
  const rows = lead ? rest : items;
  return (
    <div className="pp-stats">
      {lead && (
        <div className="pp-stats__lead">
          <span className="pp-ln">{textOf(model, first.path) || "\u00a0"}</span>
          <span className="pp-lb">{labelOf(model, first)}</span>
        </div>
      )}
      {rows.map((it) => (
        <div key={it.path} className="pp-stats__row">
          <span className="pp-stats__v">{textOf(model, it.path) || "\u2014"}</span>
          <span className="pp-stats__l">{labelOf(model, it)}</span>
        </div>
      ))}
    </div>
  );
}

/** "Level 3" on a D&D sheet; "Rank 3" for a Pathfinder slot (`slots.3.left`). */
const ORDINAL = (n, path) => (path.startsWith("slots.") ? `Rank ${n}` : `Level ${n}`);

/**
 * Spell slots as the sheet prints them: each level's total, and a diamond per
 * slot, filled once it is spent. At the table a diamond spends or regains one.
 */
function Slots({ model, items, hot }) {
  if (preparedCaster(model)) return <PreparedSlots model={model} items={items} hot={hot} />;
  const pools = items.filter((it) => model.spec(it.path)?.type === "resource");
  const rows = pools.map((it) => {
    const spec = model.spec(it.path);
    const max = model.value(`${it.path}.max`) ?? spec.max ?? 0;
    const raw = model.resources[it.path];
    const current = raw && typeof raw === "object" ? (raw.current ?? raw.value ?? max) : (raw ?? max);
    const m = /\.(\d+)(?:\.left)?$/.exec(it.path);
    const label = it.label ?? (m ? ORDINAL(m[1], it.path) : spec.label);
    return { path: it.path, label, max: typeof max === "number" ? max : 0, spent: typeof max === "number" && typeof current === "number" ? max - current : 0 };
  });
  const used = rows.filter((r) => r.max > 0 || /\.\d+(?:\.left)?$/.test(r.path));
  const per = Math.ceil(used.length / 3) || 1;
  const cols = [used.slice(0, per), used.slice(per, per * 2), used.slice(per * 2)].filter((c) => c.length);
  return (
    <div className="pp-slots">
      {cols.map((col, ci) => (
        <div key={ci} className="pp-slots__col">
          <div className="pp-slots__h">
            <span />
            <span>Total</span>
            <span>Expended</span>
          </div>
          {col.map((r) => {
            const locked = Boolean(hot?.isLocked?.(r.path));
            return (
              <div key={r.path} className="pp-slots__row">
                <span className="pp-lb">{r.label}</span>
                <span className="pp-sv">{r.max || ""}</span>
                <span className="pp-slots__dias">
                  {Array.from({ length: r.max }, (_, i) => {
                    const on = i < r.spent;
                    if (!hot || locked) return <span key={i} className={cx("pp-dia", on && "pp-dia--on")} role="img" aria-label={on ? "spent" : "unspent"} />;
                    // Pressing the next unspent slot spends it; pressing the last spent one gives it back.
                    const next = on ? i : i + 1;
                    return (
                      <button
                        key={i}
                        type="button"
                        className={cx("pp-dia", on && "pp-dia--on")}
                        aria-pressed={on}
                        aria-label={`${r.label} slot ${i + 1}`}
                        aria-disabled={hot.busy || undefined}
                        onClick={() => press(hot, { path: r.path, op: "set", value: r.max - next })}
                      />
                    );
                  })}
                  {locked && <LockedChip />}
                </span>
              </div>
            );
          })}
        </div>
      ))}
    </div>
  );
}

/**
 * A prepared caster's slots (#1514): each rank's diamonds are the spells
 * prepared in it, filled once expended. Pressing one expends or restores that
 * spell; there is no separate counter to fall out of step with it.
 */
function PreparedSlots({ model, items, hot }) {
  const ranks = new Set();
  for (const it of items) {
    const m = /^slots\.(\d+)\.left$/.exec(it.path);
    if (m && (model.value(`${it.path}.max`) ?? 0) > 0) ranks.add(Number(m[1]));
  }
  for (const r of model.entriesOf("spells")) {
    const n = spellRank(r);
    if (n !== null && r.fields?.prepared === true) ranks.add(n);
  }
  const rows = [...ranks].sort((a, b) => a - b).map((n) => ({ n, slot: preparedSlot(model, n) }));
  if (!rows.length) return <p className="faint">None yet</p>;
  const per = Math.ceil(rows.length / 3) || 1;
  const cols = [rows.slice(0, per), rows.slice(per, per * 2), rows.slice(per * 2)].filter((c) => c.length);
  return (
    <div className="pp-slots">
      {cols.map((col, ci) => (
        <div key={ci} className="pp-slots__col">
          <div className="pp-slots__h">
            <span />
            <span>Prepared</span>
            <span>Expended</span>
          </div>
          {col.map(({ n, slot }) => (
            <div key={n} className="pp-slots__row">
              <span className="pp-lb">Rank {n}</span>
              <span className="pp-sv">{slot?.max || ""}</span>
              <span className="pp-slots__dias">
                {(slot?.rows ?? []).map((r) => {
                  const on = r.fields?.expended === true;
                  const name = `Rank ${n}: ${rowName(r)}`;
                  if (!hot || hot.isLocked?.(`spells`)) {
                    return <span key={r.id} className={cx("pp-dia", on && "pp-dia--on")} role="img" aria-label={`${name}, ${on ? "expended" : "not expended"}`} />;
                  }
                  return (
                    <button
                      key={r.id}
                      type="button"
                      className={cx("pp-dia", on && "pp-dia--on")}
                      aria-pressed={on}
                      aria-label={`${name}, expended`}
                      title={rowName(r)}
                      aria-disabled={hot.busy || undefined}
                      onClick={() => press(hot, { path: "spells", row: String(r.id), column: "expended", op: "set", value: !on })}
                    />
                  );
                })}
              </span>
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

const yes = (v) => v === true || v === "true" || v === "yes";
const hasMaterial = (row) => {
  const c = fieldOf(row, "components");
  if (Array.isArray(c)) return c.some((x) => String(x).toUpperCase().startsWith("M"));
  return typeof c === "string" && /\bM\b/i.test(c);
};

/** Cantrips and spells in one table by level, as the 2024 sheet has them. */
function Spells({ model, items }) {
  const rows = [];
  for (const it of items) {
    if (model.spec(it.path)?.type !== "entries") continue;
    for (const r of model.entriesOf(it.path)) {
      const lvl = spellRank(r) ?? (it.path === "cantrips" ? 0 : null);
      rows.push({ r, lvl, key: `${it.path}-${r.id ?? rowName(r)}` });
    }
  }
  rows.sort((a, b) => (a.lvl ?? 99) - (b.lvl ?? 99) || rowName(a.r).localeCompare(rowName(b.r)));
  if (!rows.length) return <p className="faint">None yet</p>;
  return (
    <table className="pp-spells">
      <thead>
        <tr>
          <th scope="col">Level</th>
          <th scope="col">Name</th>
          <th scope="col">Casting Time</th>
          <th scope="col">Range</th>
          <th scope="col">Concentration, Ritual &amp; Required Material</th>
          <th scope="col">Notes</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(({ r, lvl, key }) => {
          const c = yes(fieldOf(r, "concentration"));
          const ri = yes(fieldOf(r, "ritual"));
          const m = hasMaterial(r);
          return (
            <tr key={key}>
              <td>{lvl ?? ""}</td>
              <th scope="row">{rowName(r)}</th>
              <td>{fieldOf(r, "casting_time") ?? ""}</td>
              <td>{fieldOf(r, "range") ?? ""}</td>
              <td className="pp-spells__crm">
                {[
                  ["C", c, "Concentration"],
                  ["R", ri, "Ritual"],
                  ["M", m, "Material"],
                ].map(([l, on, name]) => (
                  <span key={l} className="pp-check">
                    <span className={cx("pp-dia", on && "pp-dia--on")} role="img" aria-label={`${name}: ${on ? "yes" : "no"}`} />
                    {l}
                  </span>
                ))}
              </td>
              <td>{r.fields?.notes ?? ""}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** Magic item attunement: a line per slot, a diamond and the item attuned in it. */
function Attune({ model }) {
  const max = model.value("attunement.max");
  const n = typeof max === "number" && max > 0 ? max : 3;
  const attuned = model.entriesOf("inventory").filter((r) => r.fields?.attuned === true);
  // One attuned past the limit still has its line: the sheet says what is so.
  const lines = Math.max(n, attuned.length);
  return (
    <div className="pp-attune">
      {Array.from({ length: lines }, (_, i) => {
        const r = attuned[i];
        return (
          <div key={i} className="pp-attune__line">
            <span className={cx("pp-dia", r && "pp-dia--on")} role="img" aria-label={r ? "attuned" : "free"} />
            <span>{r ? rowName(r) : ""}</span>
          </div>
        );
      })}
    </div>
  );
}

/**
 * The 2014 spell page: a block per level (0 for cantrips, then 1 to 9), each
 * with its slots' total and a diamond per slot spent, and its spells with
 * their prepared circle. Levels run down three columns, as on the sheet. A
 * spell whose level isn't known is under "No level", after the rest.
 */
function Levels({ model, items, hot }) {
  const byLevel = new Map(Array.from({ length: 10 }, (_, i) => [i, []]));
  const noLevel = [];
  const slots = new Map();
  for (const it of items) {
    const spec = model.spec(it.path);
    if (spec?.type === "entries") {
      for (const r of model.entriesOf(it.path)) {
        const lvl = it.path === "cantrips" ? 0 : spellRank(r);
        (byLevel.get(lvl) ?? noLevel).push(r);
      }
    } else if (spec?.type === "resource") {
      const m = /\.(\d+)$/.exec(it.path);
      if (!m) continue;
      const max = model.value(`${it.path}.max`) ?? spec.max ?? 0;
      const raw = model.resources[it.path];
      const current = raw && typeof raw === "object" ? (raw.current ?? raw.value ?? max) : (raw ?? max);
      slots.set(Number(m[1]), { path: it.path, max: typeof max === "number" ? max : 0, spent: typeof max === "number" && typeof current === "number" ? max - current : 0 });
    }
  }
  const spellRow = (r, circle) => {
    const prepared = r.fields?.prepared === true;
    return (
      <li key={r.id ?? rowName(r)}>
        {circle && <span className={cx("pp-ring", prepared && "pp-ring--on")} role="img" aria-label={prepared ? "prepared" : "not prepared"} />}
        {rowName(r)}
      </li>
    );
  };
  const block = (lvl) => {
    const spells = byLevel.get(lvl);
    const slot = slots.get(lvl);
    const locked = Boolean(slot && hot?.isLocked?.(slot.path));
    return (
      <div key={lvl} className="pp-lvl">
        <div className="pp-lvl__head">
          <span className="pp-lvl__n">{lvl}</span>
          {lvl === 0 ? (
            <span className="pp-lvl__cantrips">Cantrips</span>
          ) : (
            <>
              <span className="pp-lvl__total">
                <span className="sr-only">Level {lvl} slots total </span>
                {slot?.max || ""}
              </span>
              <span className="pp-lvl__exp">
                {Array.from({ length: slot?.max ?? 0 }, (_, i) => {
                  const on = i < slot.spent;
                  if (!hot || locked) return <span key={i} className={cx("pp-dia", on && "pp-dia--on")} role="img" aria-label={on ? "spent" : "unspent"} />;
                  const next = on ? i : i + 1;
                  return (
                    <button
                      key={i}
                      type="button"
                      className={cx("pp-dia", on && "pp-dia--on")}
                      aria-pressed={on}
                      aria-label={`Level ${lvl} slot ${i + 1}`}
                      aria-disabled={hot.busy || undefined}
                      onClick={() => press(hot, { path: slot.path, op: "set", value: slot.max - next })}
                    />
                  );
                })}
                {locked && <LockedChip />}
              </span>
            </>
          )}
        </div>
        <ul className="pp-lvl__list">
          {spells.map((r) => spellRow(r, lvl > 0))}
          <li className="pp-lvl__blank" aria-hidden="true" />
        </ul>
      </div>
    );
  };
  // Every level, 0 to 9, as the paper sheet prints them, filled or not.
  const shown = [...byLevel.keys()];
  const cols = [shown.filter((l) => l <= 2), shown.filter((l) => l >= 3 && l <= 5), shown.filter((l) => l >= 6)].filter((c) => c.length);
  return (
    <div className="pp-levels">
      {cols.map((c, i) => (
        <div key={i} className="pp-levels__col">
          {c.map(block)}
          {i === cols.length - 1 && noLevel.length > 0 && (
            <div className="pp-lvl">
              <div className="pp-lvl__head">
                <span className="pp-lvl__cantrips">No level</span>
              </div>
              <ul className="pp-lvl__list">{noLevel.map((r) => spellRow(r, true))}</ul>
            </div>
          )}
        </div>
      ))}
    </div>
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
      return <Banner model={model} items={items} columns={group.columns ?? 2} playedBy={ctx.playedBy ?? null} />;
    case "oval":
      return <Oval model={model} items={items} />;
    case "shield":
      return <Shield model={model} items={items} title={group.title} hot={ctx.linked ? null : ctx.hot} />;
    case "pool": {
      const pools = items.filter((it) => model.spec(it.path)?.type === "resource");
      const tracks = items.filter((it) => model.spec(it.path)?.type === "track");
      return (
        <>
          {pools.length > 0 && <Pool model={model} items={pools} hot={ctx.hot} linked={ctx.linked} />}
          {tracks.map((it) => (
            <div key={it.path} className="pp-trackrow">
              <PaperTrack model={model} path={it.path} hot={ctx.linked ? null : ctx.hot} />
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
    case "stats":
      return <Stats model={model} items={items} />;
    case "slots":
      return <Slots model={model} items={items} hot={ctx.linked ? null : ctx.hot} />;
    case "spells":
      return <Spells model={model} items={items} />;
    case "attune":
      return <Attune model={model} />;
    case "levels":
      return <Levels model={model} items={items} hot={ctx.linked ? null : ctx.hot} />;
    default:
      return null;
  }
}
