/**
 * The in-world date picker (#126, design C4/C10): one component, driven only by
 * the calendar engine, so a month draws the way the server will count it.
 *
 * Two parts:
 * - `DatePicker` is the picker itself: a month grid with a column for each day
 *   of the week, festival and leap days as their own cells under the month they
 *   follow, a year and month control with the era's label (years before year 1
 *   read as "200 before DR"), and the moons' phases as text. It follows the ARIA
 *   date-picker grid: arrows move a day (up and down a week), Home and End the
 *   row's ends, PageUp and PageDown a month (with Shift, a year), Enter picks.
 * - `DateField` is the control a page uses: a button that says the date and
 *   opens the picker in a dialog (which is what a phone gets, and a desktop
 *   too: one markup). `allowPrecision` adds Day / Month / Year and "About" for
 *   the wiki (Q187).
 *
 * A date is `{ y, m, d, precision, about }`; `m` indexes the definition's
 * months. Nothing here is free text (D102).
 */

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Button, Modal, Segmented } from "../ui/index.js";
import { MAX_YEAR, toSort } from "./engine.js";
import {
  atPrecision,
  columnOf,
  cursorOf,
  eraWords,
  firstDayOf,
  groupIndexOf,
  groupsInYear,
  inGroup,
  inYear,
  kindOf,
  moonMark,
  moonText,
  safeFormat,
  sameDay,
  shiftDays,
  stepYear,
  weekShape,
  weekdayName,
} from "./view.js";
import "./DatePicker.css";

const PRECISIONS = [
  { value: "day", label: "Day" },
  { value: "month", label: "Month" },
  { value: "year", label: "Year" },
];

/**
 * The picker: a month grid (or, for month and year precision, just the controls).
 *
 * `onMoved` is told the day on show after another month or year was chosen. A parent that holds a
 * day until it is confirmed needs it: the year on show is the year the reader expects to be used.
 */
export function DatePicker({
  definition,
  value = null,
  onChange,
  onView,
  onMoved,
  precision = "day",
  initial = null,
  marks = [],
  label = "Pick a day",
  className,
}) {
  const defn = definition;
  const start = useMemo(() => {
    if (value && !value.invalid) {
      try {
        toSort(defn, value);
        return cursorOf(defn, value);
      } catch {
        /* fall through to the default */
      }
    }
    if (initial) {
      try {
        toSort(defn, initial);
        return cursorOf(defn, initial);
      } catch {
        /* fall through */
      }
    }
    return firstDayOf(defn, 1);
    // The cursor starts once; the picker is remounted to start it again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const [cursor, setCursor] = useState(start);
  const [hover, setHover] = useState(null);
  // What is typed in the year box while it is being typed; null shows the cursor's year.
  const [yearDraft, setYearDraft] = useState(null);
  const grid = useRef(null);
  const wantFocus = useRef(false);

  const groups = useMemo(() => groupsInYear(defn, cursor.y), [defn, cursor.y]);
  const gi = groupIndexOf(groups, cursor.m);
  const group = groups[gi];
  const { cols, names, wide } = weekShape(defn);
  const era = eraWords(defn);
  const hasMoons = (defn.moons || []).length > 0;

  useEffect(() => {
    onView?.(cursor);
  }, [cursor, onView]);

  // After a key moved the cursor, the focus follows it to the new cell.
  useEffect(() => {
    if (!wantFocus.current || !grid.current) return;
    wantFocus.current = false;
    const cell = grid.current.querySelector(`[data-cell="${cursor.y}:${cursor.m}:${cursor.d}"]`);
    cell?.focus();
  }, [cursor]);

  const move = (next, { focus = false, emit = false, keepDraft = false, turned = false } = {}) => {
    wantFocus.current = focus;
    if (!keepDraft) setYearDraft(null);
    setCursor(next);
    setHover(null);
    if (emit) onChange?.(atPrecision(next, precision, Boolean(value?.about)));
    else if (turned) onMoved?.(atPrecision(next, "day", Boolean(value?.about)));
  };

  // A cell that takes the focus (a click, a screen reader's cursor) becomes the cursor.
  const focusCell = (date) => {
    setHover(null);
    if (!sameDay(cursor, date)) setCursor(date);
  };

  const view = (next, opts = {}) => move(next, { emit: precision !== "day", turned: true, ...opts });

  const era0 = cursor.y > 0;
  const setYear = (y, opts) => view(inYear(defn, cursor, y), opts);
  const onYearInput = (e) => {
    const text = e.target.value;
    setYearDraft(text);
    const n = Number.parseInt(text, 10);
    if (!Number.isInteger(n) || n < 1 || n > MAX_YEAR) return;
    setYear(era0 ? n : -n, { keepDraft: true });
  };
  const onEra = (e) => {
    const n = Math.abs(cursor.y);
    setYear(e.target.value === "before" ? -n : n);
  };

  // ── the grid ─────────────────────────────────────────────────────────────
  const head = group.entry;
  const isMonth = kindOf(head) === "month";
  const lead = isMonth ? columnOf(defn, { y: cursor.y, m: group.head, d: 1 }) ?? 0 : 0;
  const rows = [];
  if (isMonth) {
    const cells = [...Array(lead).fill(null), ...Array.from({ length: head.days }, (_, i) => i + 1)];
    while (cells.length % cols) cells.push(null);
    for (let i = 0; i < cells.length; i += cols) rows.push(cells.slice(i, i + cols));
  }
  const extras = group.entries.filter(([i]) => i !== group.head || !isMonth);

  const dayDate = (m, d) => ({ y: cursor.y, m, d, precision: "day", about: false });
  const here = (date) => sameDay(cursor, date);
  const selected = (date) =>
    Boolean(value && value.precision === "day" && value.y === date.y && value.m === date.m && value.d === date.d);
  const marked = (date) => marks.some((m) => m && m.y === date.y && m.m === date.m && m.d === date.d);

  const cellLabel = (date) => {
    const parts = [safeFormat(defn, date)];
    const wd = weekdayName(defn, date);
    if (wd) parts.push(wd);
    const moons = moonText(defn, date);
    if (moons.length) parts.push(moons.join(", "));
    if (marked(date)) parts.push("today in the story");
    return parts.join(", ");
  };

  const onGridKey = (e) => {
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    const cell = e.target.closest?.("[data-cell]");
    if (!cell) return;
    let next;
    const col = Number(cell.dataset.col);
    switch (e.key) {
      case "ArrowLeft":
        next = shiftDays(defn, cursor, -1);
        break;
      case "ArrowRight":
        next = shiftDays(defn, cursor, 1);
        break;
      case "ArrowUp":
        next = shiftDays(defn, cursor, -cols);
        break;
      case "ArrowDown":
        next = shiftDays(defn, cursor, cols);
        break;
      case "Home":
        next = Number.isNaN(col) ? null : { ...cursor, d: Math.max(1, cursor.d - col) };
        break;
      case "End":
        next = Number.isNaN(col) ? null : { ...cursor, d: Math.min(head.days, cursor.d + (cols - 1 - col)) };
        break;
      case "PageUp":
        next = e.shiftKey ? inYear(defn, cursor, stepYear(cursor.y, -1)) : inGroup(defn, cursor, -1);
        break;
      case "PageDown":
        next = e.shiftKey ? inYear(defn, cursor, stepYear(cursor.y, 1)) : inGroup(defn, cursor, 1);
        break;
      default:
        return;
    }
    e.preventDefault();
    if (next) move(next, { focus: true, turned: e.key === "PageUp" || e.key === "PageDown" });
  };

  const summary = (() => {
    if (!hasMoons) return "";
    const date = hover || cursor;
    const moons = moonText(defn, date);
    return moons.length ? `${safeFormat(defn, date)}: ${moons.join(", ")}.` : "";
  })();

  // Said when the month on show changes, and the grid's name.
  const monthText = `${head.name}, ${
    cursor.y > 0 ? `${cursor.y} ${defn.era?.label || ""}` : `${-cursor.y} ${defn.era?.before_label || ""}`
  }`.trim();
  const monthOptions = groups.map((g, i) => ({ i, name: g.entry.name }));
  const showGrid = precision === "day";

  const stepGroup = (by) => view(inGroup(defn, cursor, by));

  return (
    <div className={["dp", className].filter(Boolean).join(" ")} aria-label={label} role="group">
      <div className="dp__bar">
        {precision !== "year" && (
          <div className="dp__row">
            <Button size="sm" aria-label="Previous month" onClick={() => stepGroup(-1)}>
              ‹
            </Button>
            <select
              className="field dp__month"
              aria-label="Month"
              value={gi}
              onChange={(e) => stepGroup(Number(e.target.value) - gi)}
            >
              {monthOptions.map((o) => (
                <option key={o.i} value={o.i}>
                  {o.name}
                </option>
              ))}
            </select>
            <Button size="sm" aria-label="Next month" onClick={() => stepGroup(1)}>
              ›
            </Button>
          </div>
        )}
        <div className="dp__row">
          <Button size="sm" aria-label="Previous year" onClick={() => setYear(stepYear(cursor.y, -1))}>
            ‹
          </Button>
          <input
            className="field dp__year"
            type="number"
            inputMode="numeric"
            min={1}
            max={MAX_YEAR}
            aria-label="Year"
            value={yearDraft ?? String(Math.abs(cursor.y))}
            onChange={onYearInput}
            onBlur={() => setYearDraft(null)}
          />
          {(era.after || era.before) && (
            <select
              className="field dp__era"
              aria-label="Era"
              value={era0 ? "after" : "before"}
              onChange={onEra}
            >
              <option value="after" aria-label={era.after || "Year 1 onward"}>
                {era.after}
              </option>
              <option value="before">{era.before}</option>
            </select>
          )}
          <Button size="sm" aria-label="Next year" onClick={() => setYear(stepYear(cursor.y, 1))}>
            ›
          </Button>
        </div>
      </div>

      {showGrid && <p className="dp__sr" aria-live="polite">{monthText}</p>}
      {showGrid && (
        <table
          className="dp__grid"
          role="grid"
          aria-label={monthText}
          ref={grid}
          onKeyDown={onGridKey}
          style={{ "--dp-cols": cols }}
        >
          {isMonth && (
            <>
              <thead>
                <tr>
                  {Array.from({ length: cols }, (_, c) => {
                    const long = names && names[c];
                    return (
                      <th key={c} scope="col" className="dp__wd" abbr={long || undefined}>
                        {wide ? <span className="dp__sr">Day {c + 1}</span> : long ? long.slice(0, 3) : c + 1}
                        {!wide && !long && <span className="dp__sr"> of the week</span>}
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {rows.map((row, r) => (
                  <tr key={r}>
                    {row.map((d, c) => {
                      if (d === null) return <td key={c} className="dp__blank" />;
                      const date = dayDate(group.head, d);
                      const mark = hasMoons ? moonMark(defn, date) : null;
                      return (
                        <td key={c} role="gridcell" aria-selected={selected(date)} className="dp__td">
                          <button
                            type="button"
                            className={[
                              "dp__day",
                              selected(date) && "dp__day--on",
                              marked(date) && "dp__day--mark",
                            ]
                              .filter(Boolean)
                              .join(" ")}
                            tabIndex={here(date) ? 0 : -1}
                            data-cell={`${cursor.y}:${group.head}:${d}`}
                            data-col={c}
                            aria-label={cellLabel(date)}
                            onClick={() => {
                              move(date);
                              onChange?.(atPrecision(date, "day", Boolean(value?.about)));
                            }}
                            onMouseEnter={() => setHover(date)}
                            onMouseLeave={() => setHover(null)}
                            onFocus={() => focusCell(date)}
                          >
                            {d}
                            {mark && (
                              <span className="dp__moon" aria-hidden="true">
                                {mark === "full" ? "●" : "○"}
                              </span>
                            )}
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                ))}
                {extraRows()}
              </tbody>
            </>
          )}
          {!isMonth && <tbody>{extraRows()}</tbody>}
        </table>
      )}
      {showGrid && summary && (
        <p className="dp__moons">{summary}</p>
      )}
    </div>
  );

  function extraRows() {
    return extras.map(([idx, entry]) => {
      const date = dayDate(idx, 1);
      const mark = hasMoons ? moonMark(defn, date) : null;
      return (
        <tr key={idx} className="dp__extra">
          <td role="gridcell" colSpan={cols} aria-selected={selected(date)} className="dp__td dp__td--wide">
            <button
              type="button"
              className={["dp__day", "dp__day--named", selected(date) && "dp__day--on", marked(date) && "dp__day--mark"]
                .filter(Boolean)
                .join(" ")}
              tabIndex={here(date) ? 0 : -1}
              data-cell={`${cursor.y}:${idx}:1`}
              aria-label={cellLabel(date)}
              onClick={() => {
                move(date);
                onChange?.(atPrecision(date, "day", Boolean(value?.about)));
              }}
              onMouseEnter={() => setHover(date)}
              onMouseLeave={() => setHover(null)}
              onFocus={() => focusCell(date)}
            >
              {entry.name}
              {mark && (
                <span className="dp__moon" aria-hidden="true">
                  {mark === "full" ? "●" : "○"}
                </span>
              )}
            </button>
          </td>
        </tr>
      );
    });
  }
}

/**
 * A date as a control: a button that says it, opening the picker in a dialog.
 *
 *   value          the date, or null
 *   onChange       called with the date picked (or null for "No date" when clearable)
 *   label          what the date is ("Started on"); the visible label and the name
 *   allowPrecision Day / Month / Year and "About" (the wiki, Q187)
 *   clearable      offer "No date"
 *   initial        where the picker opens when there is no value
 */
export function DateField({
  definition,
  value = null,
  onChange,
  label,
  allowPrecision = false,
  clearable = false,
  initial = null,
  placeholder = "Pick a day",
  title,
  disabled = false,
  className,
  hideLabel = false,
}) {
  const [open, setOpen] = useState(false);
  const [precision, setPrecision] = useState(value?.precision || "day");
  const [draft, setDraft] = useState(value);
  const [about, setAbout] = useState(Boolean(value?.about));
  const [view, setView] = useState(null);
  const text = safeFormat(definition, value);
  const ids = useId();

  const openIt = () => {
    setPrecision(value?.precision || "day");
    setDraft(value);
    setAbout(Boolean(value?.about));
    setOpen(true);
  };
  const close = () => setOpen(false);
  const commit = (date) => {
    onChange?.(date);
    close();
  };

  const pick = (date) => {
    if (allowPrecision) setDraft(date);
    else commit(date);
  };
  const onView = useCallback((c) => setView(c), []);
  // Turning to another month or year takes the day already chosen along: "Use this date" uses the
  // date on show. Without a chosen day there is nothing to take, and the reader still picks one.
  const turned = (date) => setDraft((was) => (was && was.precision === "day" ? date : was));

  const use = () => {
    if (precision === "day") {
      if (draft && draft.precision === "day") commit({ ...draft, about });
    } else if (view) {
      commit(atPrecision(view, precision, about));
    }
  };
  const canUse = precision === "day" ? Boolean(draft && draft.precision === "day") : Boolean(view);

  // A date picked in a different precision is not carried over as a day.
  const pickPrecision = (p) => {
    setPrecision(p);
    if (p !== "day") setDraft(null);
  };

  const name = `${label}: ${text || placeholder}`;
  return (
    <div className={["form__row", "dp__field", className].filter(Boolean).join(" ")}>
      <span className={hideLabel ? "dp__sr" : "form__lab"} id={`${ids}l`}>
        {label}
      </span>
      <div className="dp__trigger">
        <button
          type="button"
          className="field dp__open"
          aria-haspopup="dialog"
          aria-label={name}
          disabled={disabled}
          onClick={openIt}
        >
          {text || <span className="faint">{placeholder}</span>}
        </button>
        {clearable && value && (
          <Button size="sm" variant="ghost" aria-label={`Clear ${label}`} onClick={() => onChange?.(null)} disabled={disabled}>
            Clear
          </Button>
        )}
      </div>
      <Modal
        open={open}
        onClose={close}
        title={title || label}
        className="dp__modal"
        actions={
          <>
            <Button onClick={close}>Cancel</Button>
            {allowPrecision && (
              <Button variant="primary" onClick={use} why={canUse ? undefined : "Pick a day first."}>
                Use this date
              </Button>
            )}
          </>
        }
      >
        {allowPrecision && (
          <div className="dp__prec">
            <Segmented label="How exact" options={PRECISIONS} value={precision} onChange={pickPrecision} />
            <label className="dp__about">
              <input type="checkbox" checked={about} onChange={(e) => setAbout(e.target.checked)} />
              <span>About</span>
            </label>
          </div>
        )}
        {open && (
          <DatePicker
            key={precision}
            definition={definition}
            value={precision === "day" ? draft : value && value.precision === precision ? value : null}
            initial={draft || value || initial}
            precision={precision}
            onChange={precision === "day" ? pick : undefined}
            onView={onView}
            onMoved={allowPrecision ? turned : undefined}
            label={label}
          />
        )}
        {clearable && value && (
          <Button variant="ghost" onClick={() => commit(null)}>
            No date
          </Button>
        )}
      </Modal>
    </div>
  );
}
