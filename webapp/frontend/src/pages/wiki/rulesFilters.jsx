/**
 * A kind's own filters (#1242, drawn in lane6g.html, WIKI-15c): the controls
 * `KindOpen` (rulesBrowse.jsx) lays in the filter row, one component per
 * filter type the API names.
 *
 *   - range:  two short number inputs, applied on blur or Enter;
 *   - choice / multi, 12 or fewer choices: pressed buttons, each with its count;
 *   - choice / multi, more: a type-ahead that adds chips;
 *   - flag:   checkboxes, all under one "Only" label.
 *
 * Values are the URL's strings: `a,b` for a multi, `lo..hi` for a range, `1`
 * for a flag. `onSet(key, value)` takes the new string, or null to clear it.
 */

import { useId, useState, useSyncExternalStore } from "react";

export const MAX_BUTTONS = 12;
const NARROW_QUERY = "(max-width: 640px)";

const fmt = (n) => Number(n).toLocaleString("en-GB");

/** Whether the width is the one where the filter row stacks (Rules.css, 640px). */
export function useNarrow() {
  const mq = () =>
    typeof window !== "undefined" && typeof window.matchMedia === "function" ? window.matchMedia(NARROW_QUERY) : null;
  return useSyncExternalStore(
    (onChange) => {
      const list = mq();
      if (!list) return () => {};
      if (list.addEventListener) {
        list.addEventListener("change", onChange);
        return () => list.removeEventListener("change", onChange);
      }
      list.addListener?.(onChange);
      return () => list.removeListener?.(onChange);
    },
    () => Boolean(mq()?.matches),
    () => false,
  );
}

export const splitList = (v) => (v ? String(v).split(",").filter(Boolean) : []);

/** `"1..3"` to `["1", "3"]`; either side may be empty. */
export const splitRange = (v) => {
  const [lo = "", hi = ""] = String(v ?? "").split("..");
  return [lo, hi];
};

const lower = (label) => String(label).toLowerCase();

/* ── range ────────────────────────────────────────────────────────────── */

export function RangeFilter({ f, value, onSet }) {
  const id = useId();
  const [urlLo, urlHi] = splitRange(value);
  const [draft, setDraft] = useState({ lo: urlLo, hi: urlHi });
  const [seen, setSeen] = useState(value ?? "");
  if (seen !== (value ?? "")) {
    setSeen(value ?? "");
    setDraft({ lo: urlLo, hi: urlHi });
  }
  const commit = () => {
    const lo = draft.lo.trim();
    const hi = draft.hi.trim();
    const bad = (s) => s !== "" && !Number.isFinite(Number(s));
    if (bad(lo) || bad(hi)) {
      setDraft({ lo: urlLo, hi: urlHi }); // not a number: put back what is applied
      return;
    }
    let a = lo === "" ? "" : String(Number(lo));
    let b = hi === "" ? "" : String(Number(hi));
    if (a !== "" && b !== "" && Number(a) > Number(b)) [a, b] = [b, a];
    setDraft({ lo: a, hi: b });
    if (a === urlLo && b === urlHi) return;
    onSet(f.key, a === "" && b === "" ? null : `${a}..${b}`);
  };
  const onKey = (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      commit();
    }
  };
  const bounds = f.range ?? {};
  return (
    <div className="form__row fgrp">
      <span className="label">{f.label}</span>
      <div className="rkf__lvl">
        <label className="sr-only" htmlFor={`${id}a`}>
          Lowest {lower(f.label)}
        </label>
        <input
          className="field frng"
          id={`${id}a`}
          inputMode="decimal"
          autoComplete="off"
          placeholder={bounds.min != null ? String(bounds.min) : "Any"}
          value={draft.lo}
          onChange={(e) => setDraft((d) => ({ ...d, lo: e.target.value }))}
          onBlur={commit}
          onKeyDown={onKey}
        />
        <span>to</span>
        <label className="sr-only" htmlFor={`${id}b`}>
          Highest {lower(f.label)}
        </label>
        <input
          className="field frng"
          id={`${id}b`}
          inputMode="decimal"
          autoComplete="off"
          placeholder={bounds.max != null ? String(bounds.max) : "Any"}
          value={draft.hi}
          onChange={(e) => setDraft((d) => ({ ...d, hi: e.target.value }))}
          onBlur={commit}
          onKeyDown={onKey}
        />
        {f.unit && <span className="faint">{f.unit}</span>}
      </div>
    </div>
  );
}

/* ── choice and multi ─────────────────────────────────────────────────── */

function ChoiceButtons({ f, value, onSet }) {
  const id = useId();
  const picked = splitList(value);
  const multi = f.type === "multi";
  const toggle = (v) => {
    if (!multi) return onSet(f.key, picked[0] === v ? null : v);
    const next = picked.includes(v) ? picked.filter((x) => x !== v) : [...picked, v];
    return onSet(f.key, next.length ? next.join(",") : null);
  };
  return (
    <div className="form__row fgrp">
      <span className="label" id={id}>
        {f.label}
      </span>
      <div className="fch__row" role="group" aria-labelledby={id}>
        {f.choices.map((c) => (
          <button
            key={c.value}
            type="button"
            className="btn btn--sm fch"
            aria-pressed={picked.includes(c.value)}
            onClick={() => toggle(c.value)}
          >
            {c.label}
            {c.count != null && (
              <>
                {" "}
                <span className="fch__n">{fmt(c.count)}</span>
              </>
            )}
          </button>
        ))}
      </div>
    </div>
  );
}

function TypeAhead({ f, value, onSet }) {
  const id = useId();
  const [text, setText] = useState("");
  const picked = splitList(value);
  const multi = f.type === "multi";
  const labelOf = (v) => f.choices.find((c) => c.value === v)?.label ?? v;
  const left = f.choices.filter((c) => !picked.includes(c.value));
  const word = lower(f.label).replace(/s$/, "");
  const find = (t) => {
    const s = t.trim().toLowerCase();
    return s ? left.find((c) => c.label.toLowerCase() === s || c.value.toLowerCase() === s) : null;
  };
  const add = (c) => {
    onSet(f.key, multi ? [...picked, c.value].join(",") : c.value);
    setText("");
  };
  const remove = (v) => {
    const next = picked.filter((x) => x !== v);
    onSet(f.key, next.length ? next.join(",") : null);
  };
  return (
    <div className="form__row fgrp">
      <label className="label" htmlFor={`${id}i`}>
        {f.label}
      </label>
      <div className="fch__row">
        {picked.map((v) => (
          <span key={v} className="chip ftag">
            {labelOf(v)}
            <button type="button" className="ftag__x" aria-label={`Remove ${labelOf(v)}`} onClick={() => remove(v)}>
              <span aria-hidden="true">×</span>
            </button>
          </span>
        ))}
        <input
          className="field ftrait"
          id={`${id}i`}
          list={`${id}l`}
          autoComplete="off"
          placeholder={`Add a ${word}`}
          value={text}
          onChange={(e) => {
            const v = e.target.value;
            // Choosing from the list arrives whole, not as a keystroke.
            const type = e.nativeEvent?.inputType;
            const c = !type || type === "insertReplacementText" ? find(v) : null;
            if (c) add(c);
            else setText(v);
          }}
          onKeyDown={(e) => {
            if (e.key !== "Enter") return;
            e.preventDefault();
            const c = find(text);
            if (c) add(c);
          }}
        />
        <datalist id={`${id}l`}>
          {left.map((c) => (
            <option key={c.value} value={c.label} />
          ))}
        </datalist>
      </div>
    </div>
  );
}

function FlagGroup({ flags, fvals, onSet }) {
  const id = useId();
  return (
    <div className="form__row fgrp">
      <span className="label" id={id}>
        Only
      </span>
      <div className="fch__row" role="group" aria-labelledby={id}>
        {flags.map((f) => (
          <label key={f.key} className="fflag">
            <input
              type="checkbox"
              checked={fvals[f.key] === "1"}
              onChange={(e) => onSet(f.key, e.target.checked ? "1" : null)}
            />
            {f.label}
          </label>
        ))}
      </div>
    </div>
  );
}

/** One filter's control. A range is also what takes level's place. */
export function FilterControl({ f, fvals, onSet }) {
  if (f.type === "range") return <RangeFilter f={f} value={fvals[f.key]} onSet={onSet} />;
  if ((f.type === "choice" || f.type === "multi") && f.choices) {
    return f.choices.length > MAX_BUTTONS ? (
      <TypeAhead f={f} value={fvals[f.key]} onSet={onSet} />
    ) : (
      <ChoiceButtons f={f} value={fvals[f.key]} onSet={onSet} />
    );
  }
  return null;
}

/** The filters in order; every flag goes under one "Only", where the first sits. */
export function FilterControls({ filters, fvals, onSet }) {
  const flags = filters.filter((f) => f.type === "flag");
  let flagsDrawn = false;
  return filters.map((f) => {
    if (f.type !== "flag") return <FilterControl key={f.key} f={f} fvals={fvals} onSet={onSet} />;
    if (flagsDrawn) return null;
    flagsDrawn = true;
    return <FlagGroup key="__flags" flags={flags} fvals={fvals} onSet={onSet} />;
  });
}
