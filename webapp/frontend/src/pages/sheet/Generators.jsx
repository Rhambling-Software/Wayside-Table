/**
 * A step's generator, drawn (lane 11 PR 15, #737; IS-403, IS-417; lane9.html's
 * "Start a character" stills): how the numbers the step fills are made.
 *
 * - **Boosts** (PF2e): a grid of sources by attribute — ancestry, background,
 *   class, the free ones — each a row of toggles, the modifier under each
 *   column. Nothing is rolled. A toggle that can't be pressed says why.
 * - **The standard array** (5e): the numbers left to place, and a slot per
 *   ability. Drag a number to a slot, or tap one then the other (either way
 *   round): every piece is a button, so a keyboard does the same.
 * - **Point buy**: a score per ability, what each costs, and the points left.
 * - **A roll** (4d6, drop the lowest): the server rolls (D85: only here and at
 *   a new level), every die is shown with the dropped one struck, the rolls
 *   are kept with the sheet, and each is assigned to an ability.
 * - **A fixed value**: take it, and it is kept like a roll.
 *
 * The scores are ordinary source values, saved by the sheet's autosave; the
 * method chosen and the boosts are the step's own choices (`creation`).
 */

import { useId, useRef, useState } from "react";
import { Button, Dice, InlineError, Segmented, useAsync } from "../../ui/index.js";
import { rollForSheet } from "../../api/sheets.js";
import { focusSoon } from "../../utils/focusSoon.js";
import {
  ABILITY_WORDS,
  arrayTap,
  assignmentOf,
  boostCounts,
  boostSources,
  boostWhy,
  describeDice,
  keyOf,
  methodId,
  methodsOf,
  numberWord,
  poolOf,
  pointsSpent,
  rollsFor,
  sourceSentence,
} from "./creation.js";
import { signed } from "./model.js";

const shortOf = (definition, key) => definition?.repeat?.abilities?.params?.[key]?.short ?? (ABILITY_WORDS[key] ?? key).slice(0, 3);

/* ── Which method ─────────────────────────────────────────────────────────── */

export function MethodChoice({ definition, generator, value, onChange }) {
  const methods = methodsOf(definition, generator);
  if (methods.length < 2) return null;
  return (
    <Segmented
      className="sc__methods"
      label="How the scores are set"
      value={value ?? null}
      onChange={onChange}
      options={methods.map((m) => ({ value: methodId(m), label: m.label ?? m.kind }))}
    />
  );
}

/* ── PF2e: boosts by source ───────────────────────────────────────────────── */

export function BoostGrid({ definition, generator, paths, method, grid, picked, onGrid }) {
  const keys = paths.map((p) => keyOf(generator, p));
  const sources = boostSources(method, picked, keys);
  const flaws = sources.flatMap((s) => s.flaws);
  const counts = boostCounts(method, { ...grid, flaws }, keys);
  const cap = method.cap ?? null;
  const free = sources.find((s) => s.id === "free");
  const freeLeft = free ? free.count - (grid?.free ?? []).length : 0;

  const toggle = (source, key) => {
    const mine = grid?.[source.id] ?? [];
    const next = mine.includes(key) ? mine.filter((k) => k !== key) : [...mine, key];
    onGrid({ ...(grid ?? {}), [source.id]: next, flaws });
  };

  const sentences = sources.map(sourceSentence).filter(Boolean);
  // What cannot be pressed now, said once in words (a source that has given all its boosts, an attribute at the cap).
  const unavailable = [
    ...new Set(
      sources.flatMap((source) => {
        const out = [];
        // A source that can only boost some attributes: the others are greyed, and this says which it does.
        const can = keys.filter((k) => source.options.includes(k));
        if (can.length > 0 && can.length < keys.length) {
          out.push(`${source.label} boosts only ${can.map((k) => ABILITY_WORDS[k] ?? k).join(" or ")}`);
        }
        for (const k of can) {
          if ((grid?.[source.id] ?? []).includes(k)) continue;
          const why = boostWhy(source, grid, k, counts, cap);
          if (why) out.push(why);
        }
        return out;
      }),
    ),
  ];
  return (
    <div className="sc__boosts">
      <p className="muted">
        Every attribute starts at +0. Each source gives boosts; a boost is +1{cap !== null ? `, and none may pass +${cap}` : ""}.
        {freeLeft > 0 ? ` ${freeLeft === 1 ? "1 free boost is" : `${numberWord(freeLeft)} free boosts are`} left to place.` : ""}
      </p>
      <div className="boost" role="table" aria-label="Boosts by source">
        <div className="boost__row" role="row">
          <span role="columnheader" className="boost__src">
            <span className="sr-only">Source</span>
          </span>
          {keys.map((k) => (
            <span key={k} role="columnheader" className="boost__h">
              <abbr title={ABILITY_WORDS[k] ?? k}>{shortOf(definition, k)}</abbr>
            </span>
          ))}
        </div>
        {sources.map((source) => (
          <div key={source.id} className="boost__row" role="row">
            <span role="rowheader" className="boost__src">
              {source.label}
            </span>
            {keys.map((k) => {
              const on = (grid?.[source.id] ?? []).includes(k);
              const why = on ? null : boostWhy(source, grid, k, counts, cap);
              const word = ABILITY_WORDS[k] ?? k;
              return (
                <span key={k} role="cell" className="boost__b">
                  <button
                    type="button"
                    className={`boost__t${on ? " is-on" : ""}`}
                    aria-pressed={on}
                    aria-disabled={why ? true : undefined}
                    aria-label={`${source.label}: boost ${word}`}
                    title={why ?? undefined}
                    onClick={() => !why && toggle(source, k)}
                  >
                    <i aria-hidden="true" />
                  </button>
                  {why && <span className="sr-only">{why}</span>}
                </span>
              );
            })}
          </div>
        ))}
        {flaws.length > 0 && (
          <div className="boost__row" role="row">
            <span role="rowheader" className="boost__src">
              Flaw
            </span>
            {keys.map((k) => (
              <span key={k} role="cell" className="boost__b">
                {flaws.includes(k) ? `${signed(-flaws.filter((f) => f === k).length)}` : <span className="sr-only">none</span>}
              </span>
            ))}
          </div>
        )}
        <div className="boost__row boost__row--tot" role="row">
          <span role="rowheader" className="boost__src">
            <b>Modifier</b>
          </span>
          {keys.map((k) => (
            <span key={k} role="cell" className="boost__tot">
              {signed(counts[k])}
            </span>
          ))}
        </div>
      </div>
      {sentences.length > 0 && <p className="form__hint">{sentences.join(" ")}</p>}
      {unavailable.length > 0 && <p className="form__hint sc__unavailable">Not available now: {unavailable.join(". ")}.</p>}
    </div>
  );
}

/* ── 5e: the standard array ───────────────────────────────────────────────── */

export function StandardArray({ definition, generator, paths, method, model, onScore }) {
  const keys = paths.map((p) => keyOf(generator, p));
  const scores = Object.fromEntries(paths.map((p, i) => [keys[i], model.sheet?.data?.[p] ?? null]));
  const placed = Object.values(scores).filter((v) => v !== null && v !== undefined);
  const pool = poolOf(method.values ?? [], placed);
  const [picked, setPicked] = useState(null);
  const [dragging, setDragging] = useState(null);
  const statusId = useId();

  const apply = ({ picked: next, set }) => {
    setPicked(next);
    for (const [k, v] of Object.entries(set)) onScore(paths[keys.indexOf(k)], v);
  };
  const slots = useRef(null);
  const tap = (target) => {
    const next = arrayTap(picked, target, { pool, scores });
    apply(next);
    // A number that was placed leaves the pool: on to the ability it went to (#1754).
    const to = target.chip === undefined ? undefined : Object.keys(next.set)[0];
    if (to !== undefined) focusSoon(() => slots.current?.querySelector(`[data-ability="${to}"]`));
  };

  const said =
    picked?.chip !== undefined
      ? `${pool[picked.chip]} chosen: now an ability.`
      : picked?.slot !== undefined
        ? `${ABILITY_WORDS[picked.slot] ?? picked.slot} chosen: now a number${scores[picked.slot] != null ? ", another ability to swap, or the same one to give its number back" : ""}.`
        : "";

  return (
    <div className="sc__array">
      <p className="muted">Drag a number to an ability, or tap both.</p>
      <div className="sc__pool" aria-label="Left to place" role="group">
        {pool.map((v, i) => (
          <button
            key={`${v}-${i}`}
            type="button"
            className={`chip sc__num${picked?.chip === i ? " is-on" : ""}`}
            aria-pressed={picked?.chip === i}
            draggable
            onDragStart={(e) => {
              setDragging(i);
              e.dataTransfer?.setData?.("text/plain", String(v));
            }}
            onDragEnd={() => setDragging(null)}
            onClick={() => tap({ chip: i })}
          >
            {v}
          </button>
        ))}
        <span className="rem">{pool.length ? "left to place" : "all placed"}</span>
      </div>
      <div className="sc__slots" role="group" aria-label="Abilities" ref={slots}>
        {keys.map((k) => {
          const v = scores[k];
          const on = picked?.slot === k;
          return (
            <button
              key={k}
              type="button"
              className={`sc__slot${v != null ? " is-set" : ""}${on ? " is-on" : ""}`}
              aria-pressed={on}
              aria-label={`${ABILITY_WORDS[k] ?? k}, ${v != null ? v : "empty"}`}
              data-ability={k}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                if (dragging !== null) apply(arrayTap({ chip: dragging }, { slot: k }, { pool, scores }));
                setDragging(null);
              }}
              onClick={() => tap({ slot: k })}
            >
              <b aria-hidden="true">{v ?? "·"}</b>
              <small aria-hidden="true">{shortOf(definition, k)}</small>
            </button>
          );
        })}
      </div>
      <p className="sr-only" role="status" id={statusId}>
        {said}
      </p>
    </div>
  );
}

/* ── Point buy ────────────────────────────────────────────────────────────── */

export function PointBuy({ definition, generator, paths, method, model, onScore }) {
  const keys = paths.map((p) => keyOf(generator, p));
  const scores = paths.map((p) => model.sheet?.data?.[p] ?? null);
  const spent = pointsSpent(method, scores);
  const over = spent > method.budget;
  const id = useId();
  return (
    <div className="sc__buy">
      {method.hint && <p className="muted">{method.hint}</p>}
      <div className="sc__scroll">
        <table className="tbl cs__tbl pbuy">
          <thead>
            <tr>
              <th scope="col">
                <span className="sr-only">Ability</span>
              </th>
              {keys.map((k) => (
                <th key={k} scope="col">
                  <abbr title={ABILITY_WORDS[k] ?? k}>{shortOf(definition, k)}</abbr>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">Score</th>
              {paths.map((p, i) => {
                const v = scores[i];
                const bad = v !== null && (v < method.floor || v > method.ceil);
                return (
                  <td key={p}>
                    <input
                      className="field field--sm sc__score"
                      type="number"
                      inputMode="numeric"
                      min={method.floor}
                      max={method.ceil}
                      value={v ?? ""}
                      aria-label={`${ABILITY_WORDS[keys[i]] ?? keys[i]} score`}
                      aria-invalid={bad || over ? true : undefined}
                      aria-describedby={`${id}-spent`}
                      onChange={(e) => onScore(p, e.target.value === "" ? null : Number(e.target.value))}
                    />
                  </td>
                );
              })}
            </tr>
            <tr>
              <th scope="row">Cost</th>
              {scores.map((v, i) => (
                <td key={paths[i]}>{Number.isInteger(v) && method.cost?.[String(v)] !== undefined ? method.cost[String(v)] : "—"}</td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
      <p className={over ? "form__err" : "form__hint"} id={`${id}-spent`} role="status">
        <b>
          {spent} of {method.budget} spent.
        </b>
        {over ? ` That is ${spent - method.budget} too many.` : ""}
      </p>
    </div>
  );
}


/* ── A roll (4d6, drop the lowest) and a fixed value ──────────────────────── */

const methodWords = (method) => {
  if (method.kind === "fixed") return "The value is kept with the sheet.";
  const none = method.times > 1 ? "1 roll each: the method allows no re-roll." : "The method allows no re-roll.";
  const again = method.reroll === "none" ? none : method.reroll === "once" ? "The method allows 1 re-roll." : "";
  return `The dice are kept with the sheet. ${again}`.trim();
};

export function RollMethod({ campaignId, definition, generator, paths, method, model, stepId, onRolled, onScore }) {
  const keys = paths.map((p) => keyOf(generator, p));
  const rolls = rollsFor(model.sheet, generator, methodId(method));
  const last = rolls[rolls.length - 1] ?? null;
  const results = last?.results ?? [];
  const scores = Object.fromEntries(paths.map((p, i) => [keys[i], model.sheet?.data?.[p] ?? null]));
  const assigned = assignmentOf(results, keys, scores);
  const again = method.kind === "roll" && (method.reroll === "any" || (method.reroll === "once" && rolls.length < 2));
  const roll = useAsync(async () => {
    const answer = await rollForSheet(campaignId, model.sheet.id, { generator, method: methodId(method), step: stepId });
    onRolled(answer.roll);
    return answer;
  });
  const scalar = method.kind === "roll" && paths.length === results.length;

  const assign = (index, key) => {
    const was = assigned[index];
    if (was) onScore(paths[keys.indexOf(was)], null);
    if (key) onScore(paths[keys.indexOf(key)], results[index].total);
  };

  return (
    <div className="sc__roll">
      <p className="muted">
        {method.kind === "fixed"
          ? `${method.label ?? "A fixed value"}. `
          : `${method.times > 1 ? `${numberWord(method.times)} rolls, ${describeDice(method.expr)}. ` : `1 roll of ${method.expr}. `}`}
        {methodWords(method)}
      </p>
      {(!last || again) && (
        <Button variant={last ? "default" : "primary"} busy={roll.busy} onClick={() => roll.run()}>
          {last ? "Roll again" : method.kind === "fixed" ? "Take it" : "Roll the dice"}
        </Button>
      )}
      {roll.failed && <InlineError onRetry={roll.error?.status === 409 ? undefined : roll.retry}>{roll.error?.message ?? "Wayside Table couldn’t roll the dice."}</InlineError>}
      {last && (
        <div className="sc__scroll">
          <table className="tbl cs__tbl">
            <thead>
              <tr>
                <th scope="col">Roll</th>
                <th scope="col">Dice</th>
                <th scope="col">Total</th>
                {scalar && <th scope="col">Assign to</th>}
              </tr>
            </thead>
            <tbody>
              {results.map((r, i) => (
                <tr key={i}>
                  <td>{i + 1}</td>
                  <td>{r.dice?.length ? <Dice dice={r.dice} /> : "—"}</td>
                  <td>
                    <b>{r.total}</b>
                  </td>
                  {scalar && (
                    <td>
                      <select
                        className="field field--sm"
                        aria-label={`Assign roll ${i + 1} (${r.total}) to`}
                        value={assigned[i] ?? ""}
                        onChange={(e) => assign(i, e.target.value || null)}
                      >
                        <option value="">Choose…</option>
                        {keys.map((k) => (
                          <option key={k} value={k} disabled={assigned.includes(k) && assigned[i] !== k}>
                            {shortOf(definition, k)}
                          </option>
                        ))}
                      </select>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/** A fixed value: taken through the same route as a roll, so it is kept the same way. */
export function FixedMethod(props) {
  const { paths, onScore } = props;
  const target = paths.length === 1 ? paths[0] : null;
  return (
    <div className="sc__fixed">
      <RollMethod
        {...props}
        onRolled={(record) => {
          props.onRolled(record);
          const value = record?.results?.[0]?.total;
          if (target && typeof value === "number") onScore(target, value);
        }}
      />
    </div>
  );
}
