/**
 * The sheet's inputs (lane 11 PR 10, #737; the drawing's "Editing, and who
 * sees what"). One control per kind of *source* field; a computed value is
 * never an input here, it stays text and is worked out again as its sources
 * change (`live.js`).
 *
 * Everything takes `ed`, the page's editing hand (`makeEd` in `SheetPage.jsx`):
 * `ed.edit(path, value)` writes a value into the draft, `ed.isLocked(path)`
 * says whether this reader may not change a field (the GM's lock), and
 * `ed.problems` are the 422's `{path, message}`. Rank pips, tracks and
 * resources at the table are PR 11's; a rank is the one control from the
 * hot half's neighbours that is a source value, so it is drawn here.
 */

import { useEffect, useId, useRef, useState } from "react";
import { AudienceControl, Button, Chip, Icon, RankPips, cx, sameAudience } from "../../ui/index.js";
import { fetchSheetPicker } from "../../api/sheets.js";
import { ADD_A_ROW, LOCKED_BY_THE_GM, REMOVE_A_ROW, SET_BY_THE_GM } from "../../vocabulary.js";
import { rowPlace } from "../../utils/focusSoon.js";
import { capitalise, plain } from "./model.js";
import { problemsFor } from "./editState.js";

/* ── Which fields are inputs ──────────────────────────────────────────────── */

const NUMBERS = new Set(["int", "number", "quantity", "modifier", "dots", "percentile"]);
const TEXTS = new Set(["str", "dice_expr", "die"]);
const EDITABLE = new Set([...NUMBERS, ...TEXTS, "text", "bool", "enum", "tags", "rank"]);

/** A source field a person types: not computed, not the hot half, not prose, not content rows. */
export const isEditable = (spec) => Boolean(spec) && EDITABLE.has(spec.type);

/** The words for a value: a chosen row from content is its name. */
export function valueText(raw) {
  if (raw === null || raw === undefined) return "";
  if (Array.isArray(raw)) return raw.map(valueText).join(", ");
  if (typeof raw === "object") return raw.name ?? "";
  if (typeof raw === "boolean") return raw ? "yes" : "no";
  return typeof raw === "number" ? plain(raw) : String(raw);
}

/* ── The GM's lock, and what a player sees of it ──────────────────────────── */

export function LockedChip({ held = false }) {
  return (
    <Chip icon="lock" className="cs__locked">
      {held ? SET_BY_THE_GM : LOCKED_BY_THE_GM}
    </Chip>
  );
}

/** The GM's toggle: pressed is locked. Named for what it does, so a screen reader hears both. */
export function LockButton({ ed, lockKey, label }) {
  if (!ed?.canLock) return null;
  const on = ed.isLockedKey(lockKey);
  return (
    <button
      type="button"
      className="linkish cs__lockbtn"
      aria-pressed={on}
      aria-label={on ? `Unlock ${label}` : `Lock ${label}`}
      title={on ? "Locked: only you can change it" : "Lock it so the player can’t change it"}
      onClick={() => ed.setLock(lockKey, !on)}
    >
      <Icon name="lock" />
      <span aria-hidden="true">{on ? "Locked" : "Lock"}</span>
    </button>
  );
}

/* ── Controls ─────────────────────────────────────────────────────────────── */

const fmt = (v) => (typeof v === "number" && Number.isFinite(v) ? String(v) : "");

/** What is wrong with a number, by the definition's own limits, before it is sent. */
export function numberProblem(spec, n) {
  if (spec?.type === "int" || spec?.type === "modifier" || spec?.type === "dots") {
    if (!Number.isInteger(n)) return "is a whole number";
  }
  if (typeof spec?.min === "number" && n < spec.min) return `is at least ${spec.min}`;
  if (typeof spec?.max === "number" && n > spec.max) return `is at most ${spec.max}`;
  return null;
}

/**
 * A number the person is typing: "-" and "" are on the way to one, not values.
 * A number outside the definition's limits is said so at once and is not put
 * in the draft, so nothing is sent that the server would refuse. When the
 * value is changed under it (a refused save put back) the field follows, even
 * while it has focus.
 */
function NumberInput({ id, value, onChange, spec, label, readOnly, describedBy, invalid, className }) {
  const [text, setText] = useState(fmt(value));
  const [local, setLocal] = useState(null);
  const ref = useRef(null);
  const typed = useRef(undefined);
  // The value before this typing: what the draft goes back to when a number
  // that was fine so far ("2") turns out not to be ("25"), so that its first
  // digits are never what is saved (#1753).
  const before = useRef(value ?? null);
  const msgId = useId();
  useEffect(() => {
    const mine = typed.current;
    if (mine !== undefined && (value ?? null) === mine) return;
    typed.current = undefined;
    before.current = value ?? null;
    setText(fmt(value));
    setLocal(null);
  }, [value]);
  const shown = local ? [describedBy, msgId].filter(Boolean).join(" ") : describedBy;
  return (
    <>
      <input
        ref={ref}
        id={id}
        className={cx("field", "field--sm", "cs__num", className)}
        type="number"
        inputMode={spec?.type === "int" || spec?.type === "modifier" ? "numeric" : "decimal"}
        min={spec?.min}
        max={spec?.max}
        step={spec?.type === "number" || spec?.type === "quantity" ? "any" : 1}
        value={text}
        readOnly={readOnly}
        aria-label={label}
        aria-describedby={shown}
        aria-invalid={invalid || local ? true : undefined}
        onFocus={() => {
          if (!local) before.current = value ?? null;
        }}
        onChange={(e) => {
          const t = e.target.value;
          setText(t);
          if (t === "") {
            setLocal(null);
            typed.current = null;
            onChange(null);
            return;
          }
          const n = Number(t);
          if (!Number.isFinite(n)) return;
          const wrong = numberProblem(spec, n);
          setLocal(wrong);
          if (!wrong) {
            typed.current = n;
            onChange(n);
          } else if ((value ?? null) !== before.current) {
            typed.current = before.current;
            onChange(before.current);
          }
        }}
        onBlur={() => {
          if (!local) setText(fmt(value));
        }}
      />
      {local && (
        <p className="form__err cs__err" id={msgId}>
          <Icon name="warning" />
          <span>{`${capitalise(local)}.`}</span>
        </p>
      )}
    </>
  );
}

/** A choice from the definition, or from content; content's choices also take free text (L8). */
function EnumInput({ id, spec, path, value, onChange, label, readOnly, describedBy, invalid, ed }) {
  const listId = useId();
  const [names, setNames] = useState(null);
  const text = valueText(value);
  const fixed = Array.isArray(spec.choices) && !spec.free && !spec.from;
  if (fixed) {
    return (
      <select
        id={id}
        className="field field--sm"
        value={text}
        disabled={readOnly}
        aria-label={label}
        aria-describedby={describedBy}
        aria-invalid={invalid ? true : undefined}
        onChange={(e) => onChange(e.target.value === "" ? null : e.target.value)}
      >
        {!text || !spec.choices.includes(text) ? <option value="">{text || "—"}</option> : null}
        {spec.choices.map((c) => (
          <option key={c} value={c}>
            {c}
          </option>
        ))}
      </select>
    );
  }
  const choices = names ?? (Array.isArray(spec.choices) ? spec.choices : []);
  // What the loaded content offers is asked for once, when the field is first used.
  const load = () => {
    if (names !== null || !spec.from || !ed?.suggest) return;
    setNames([]);
    ed.suggest(path).then((found) => setNames(found ?? []));
  };
  return (
    <>
      <input
        id={id}
        className="field field--sm"
        type="text"
        list={choices.length ? listId : undefined}
        value={text}
        readOnly={readOnly}
        aria-label={label}
        aria-describedby={describedBy}
        aria-invalid={invalid ? true : undefined}
        autoComplete="off"
        onFocus={load}
        onChange={(e) => onChange(e.target.value === "" ? null : e.target.value)}
      />
      {choices.length > 0 && (
        <datalist id={listId}>
          {choices.map((c) => (
            <option key={c} value={c} />
          ))}
        </datalist>
      )}
    </>
  );
}

/** Tags are a comma-separated line; each piece is one tag. */
function TagsInput({ id, value, onChange, label, readOnly, describedBy, invalid }) {
  const [text, setText] = useState(valueText(value));
  const ref = useRef(null);
  const typed = useRef(null);
  useEffect(() => {
    // Follows a change that was not typed here (a refused save put back), focused or not.
    if (typed.current !== null && typed.current === valueText(value)) return;
    typed.current = null;
    setText(valueText(value));
  }, [value]);
  return (
    <input
      ref={ref}
      id={id}
      className="field field--sm"
      type="text"
      value={text}
      readOnly={readOnly}
      aria-label={label}
      aria-describedby={describedBy}
      aria-invalid={invalid ? true : undefined}
      onChange={(e) => {
        setText(e.target.value);
        const tags = e.target.value
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean);
        typed.current = tags.join(", ");
        onChange(tags.length ? tags : null);
      }}
      onBlur={() => setText(valueText(value))}
    />
  );
}

/**
 * A rank as pips a person can press (RankPips as a control). Each pip is a
 * button named for the rank it sets; pressing the rank you are on lowers it
 * by one, so Untrained is one press from Trained. The word is the rank, as
 * RankPips draws it.
 */
export function RankControl({ label, value, scale, onChange, readOnly = false }) {
  const i = Math.min(Math.max(0, value ?? 0), scale.length - 1);
  if (readOnly) return <RankPips value={i} scale={scale} />;
  return (
    <span className="rank rank--ctl" role="group" aria-label={`${label}: ${scale[i]}`}>
      <span className="rank__pips">
        {scale.slice(1).map((name, n) => (
          <button
            key={name}
            type="button"
            className={cx("rank__pip", n < i && "on")}
            aria-pressed={n + 1 <= i}
            aria-label={`${label}: ${name}`}
            title={name}
            onClick={() => onChange(n + 1 === i ? n : n + 1)}
          >
            <i aria-hidden="true" />
          </button>
        ))}
      </span>
      <span className="rank__word">{scale[i]}</span>
    </span>
  );
}

/** One control for one value; `spec` says which. Null when the type is not one a person types. */
export function ValueControl({ spec, path, value, onChange, label, id, readOnly, describedBy, invalid, scales, ed }) {
  if (NUMBERS.has(spec.type)) {
    return (
      <NumberInput
        id={id}
        spec={spec}
        value={value}
        onChange={onChange}
        label={label}
        readOnly={readOnly}
        describedBy={describedBy}
        invalid={invalid}
      />
    );
  }
  if (TEXTS.has(spec.type)) {
    if (spec.type === "die" && Array.isArray(spec.steps)) {
      return (
        <select
          id={id}
          className="field field--sm"
          value={value ?? ""}
          disabled={readOnly}
          aria-label={label}
          aria-describedby={describedBy}
          onChange={(e) => onChange(e.target.value === "" ? null : e.target.value)}
        >
          <option value="">—</option>
          {spec.steps.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
      );
    }
    return (
      <input
        id={id}
        className="field field--sm"
        type="text"
        maxLength={spec.max_length}
        value={value ?? ""}
        readOnly={readOnly}
        aria-label={label}
        aria-describedby={describedBy}
        aria-invalid={invalid ? true : undefined}
        onChange={(e) => onChange(e.target.value === "" ? null : e.target.value)}
      />
    );
  }
  if (spec.type === "text") {
    return (
      <textarea
        id={id}
        className="field field--sm"
        rows={2}
        maxLength={spec.max_length}
        value={value ?? ""}
        readOnly={readOnly}
        aria-label={label}
        aria-describedby={describedBy}
        aria-invalid={invalid ? true : undefined}
        onChange={(e) => onChange(e.target.value === "" ? null : e.target.value)}
      />
    );
  }
  if (spec.type === "bool") {
    return (
      <input
        id={id}
        type="checkbox"
        checked={value === true}
        disabled={readOnly}
        aria-label={label}
        aria-describedby={describedBy}
        onChange={(e) => onChange(e.target.checked)}
      />
    );
  }
  if (spec.type === "enum") {
    return (
      <EnumInput
        id={id}
        spec={spec}
        path={path}
        value={value}
        onChange={onChange}
        label={label}
        readOnly={readOnly}
        describedBy={describedBy}
        invalid={invalid}
        ed={ed}
      />
    );
  }
  if (spec.type === "tags") {
    return (
      <TagsInput id={id} value={value} onChange={onChange} label={label} readOnly={readOnly} describedBy={describedBy} invalid={invalid} />
    );
  }
  if (spec.type === "rank") {
    const names = scales?.[spec.scale]?.names;
    if (!names) return null;
    const index = typeof value === "number" ? value : Math.max(0, names.indexOf(value));
    return <RankControl label={label} value={index} scale={names} onChange={onChange} readOnly={readOnly} />;
  }
  return null;
}

/* ── A source field: label, control, marker, its own problem ──────────────── */

function Problems({ id, problems }) {
  if (!problems.length) return null;
  return (
    <p className="form__err cs__err" id={id}>
      <Icon name="warning" />
      <span>{problems.map((p) => `${capitalise(p.message)}.`).join(" ")}</span>
    </p>
  );
}

/** A named value of one field: what the header names and the cards' own lines. */
export function SourceField({ model, path, ed, label }) {
  const spec = model.spec(path);
  const id = useId();
  if (!isEditable(spec)) return null;
  const text = label ?? spec.label;
  const locked = ed.isLocked(path);
  const problems = problemsFor(ed.problems, path);
  const errId = problems.length ? `${id}-e` : undefined;
  const raw = model.value(path);
  const control = (
    <ValueControl
      spec={spec}
      path={path}
      value={raw}
      onChange={(v) => ed.edit(path, v)}
      label={text}
      id={id}
      readOnly={locked}
      describedBy={errId}
      invalid={problems.length > 0}
      scales={model.definition?.scales}
      ed={ed}
    />
  );
  return (
    <div className={cx("csf", spec.type === "bool" && "csf--check", locked && "csf--locked")}>
      {/* The label, what marks it the GM's, and the lock sit on one line above the control. */}
      <div className="csf__head">
        {/* Pips are a group, not a control a label can point at. */}
        {spec.type === "rank" ? (
          <span className="csf__l">{text}</span>
        ) : (
          <label className="csf__l" htmlFor={id}>
            {text}
          </label>
        )}
        {locked && <LockedChip held={ed.isHeld?.(path)} />}
        <LockButton ed={ed} lockKey={path} label={text} />
      </div>
      {control}
      <Problems id={errId} problems={problems} />
    </div>
  );
}

/* ── Rows the sheet's owner types: the generic sheet's, and the lores ─────── */

function newRow(rowSpec) {
  const row = {};
  for (const [key, col] of Object.entries(rowSpec)) if (col && col.default !== undefined) row[key] = col.default;
  return row;
}

export function RowsEditor({ model, path, ed }) {
  const spec = model.spec(path);
  const id = useId();
  if (!spec || spec.type !== "rows") return null;
  const columns = Object.entries(spec.row ?? {});
  const rows = Array.isArray(model.value(path)) ? model.value(path) : [];
  const locked = ed.isLocked(path);
  const problems = problemsFor(ed.problems, path);
  const set = (next) => ed.edit(path, next);
  return (
    <div
      role="group"
      aria-labelledby={`${id}-l`}
      className={cx("csf", "csf--rows", locked && "csf--locked")}
      aria-describedby={problems.length ? `${id}-e` : undefined}
    >
      <div className="csf__l">
        <span id={`${id}-l`} tabIndex={-1}>
          {spec.label}
        </span>
        {locked && <LockedChip />}
        <LockButton ed={ed} lockKey={path} label={spec.label} />
      </div>
      {rows.length > 0 && (
        <ul className="cs__rowsedit">
          {rows.map((row, i) => (
            <li key={row?.id ?? i}>
              {columns.map(([key, col]) => {
                const at = `${path}[${i}].${key}`;
                const own = problems.filter((p) => p.path === at);
                const ownId = own.length ? `${id}-c${i}-${key}` : undefined;
                const title = col.label ?? capitalise(key);
                return (
                  <div key={key} className="cs__cell">
                    <span className="cs__cellt" aria-hidden="true">
                      {title}
                    </span>
                    <ValueControl
                      spec={col}
                      path={at}
                      value={row?.[key]}
                      label={`${title}, row ${i + 1}`}
                      readOnly={locked}
                      invalid={own.length > 0}
                      describedBy={ownId}
                      scales={model.definition?.scales}
                      ed={ed}
                      onChange={(v) => set(rows.map((r, j) => (j === i ? { ...r, [key]: v } : r)))}
                    />
                    {own.length > 0 && <Problems id={ownId} problems={own} />}
                  </div>
                );
              })}
              {!locked && (
                <button
                  type="button"
                  className="linkish cs__rm"
                  aria-label={`${REMOVE_A_ROW}: ${spec.label}, row ${i + 1}`}
                  data-rowact={`remove-${path}`}
                  onClick={(e) => {
                    const next = rowPlace(e.currentTarget, `${id}-l`);
                    set(rows.filter((_, j) => j !== i));
                    next();
                  }}
                >
                  <Icon name="close" />
                  <span aria-hidden="true">Remove</span>
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {!locked && (
        <div className="row-wrap">
          <Button variant="ghost" size="sm" aria-label={`${ADD_A_ROW}: ${spec.label}`} onClick={() => set([...rows, newRow(spec.row ?? {})])}>
            <Icon name="add" />
            {ADD_A_ROW}
          </Button>
        </div>
      )}
      <Problems id={problems.length ? `${id}-e` : undefined} problems={problems.filter((p) => !/\]\./.test(p.path))} />
    </div>
  );
}

/* ── Who sees a group ─────────────────────────────────────────────────────── */

/**
 * The picker on a group. The pill is the group's audience now; the choice is
 * kept when the picker closes, once, as a thread's is. A character's choices
 * leave out "GMs only" (L5): the player always reads their whole sheet.
 */
export function GroupAudience({ ed, groupKey, current, label }) {
  const [pending, setPending] = useState(null);
  const value = pending ?? current;
  const problems = problemsFor(ed.problems, `visibility.${groupKey}`);
  const options = ed.entityKind === "character" ? ["table", "party", "mine", "chosen"] : undefined;
  return (
    <span className="row-wrap cs__aud">
      <AudienceControl
        value={value}
        onChange={setPending}
        onDone={(v) => {
          setPending(null);
          if (v && !sameAudience(v, current)) ed.setAudience(groupKey, v);
        }}
        roster={ed.roster}
        gm={ed.isGm}
        use="article"
        options={options}
        label={`Who can see ${label}`}
      />
      {problems.length > 0 && <Problems problems={problems} />}
    </span>
  );
}

export function GroupLock({ ed, lockKey, label }) {
  return <LockButton ed={ed} lockKey={lockKey} label={label} />;
}

/** Suggestions from the loaded content for a field that names something (a class, a heritage). */
export function suggester(campaignId, sheetId) {
  return async (path) => {
    try {
      const found = await fetchSheetPicker(campaignId, sheetId, { field: path, limit: 30 });
      return [...new Set((found?.results ?? []).map((r) => r.name).filter(Boolean))];
    } catch {
      return [];
    }
  };
}
