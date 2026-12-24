/**
 * The sheet's controls at the table (lane 11 PR 11, #737; the drawing's
 * "From the loaded content" and "Ossian's HP from his phone" stills): spells
 * with Cast and the expended toggle, and conditions with their −/+. (The
 * temporary hit points and Refocus are `HotBits.jsx`'s, for `Fields.jsx`.)
 *
 * Every one of them is a hot write (`hot.apply`, `hot.rest`): no version, no
 * Save, and no dice (D85) — Cast spends a slot, it does not roll the spell.
 */

import { useEffect, useRef, useState } from "react";
import { Button, Chip, Field, Icon, InlineError, Modal, Picker, cx } from "../../ui/index.js";
import { fetchSheetPicker } from "../../api/sheets.js";
import { focusIfLost } from "../../utils/focusSoon.js";
import { ADD_A_CONDITION, CAST, EXPENDED } from "../../vocabulary.js";
import { GoneChip } from "./Fields.jsx";
import { LockedChip } from "./EditFields.jsx";
import { conditionName, currentOf, knownConditions } from "./hot.js";
import { plain, rowName } from "./model.js";
import "./Hot.css";

/* ── Spells: Cast, and the expended toggle (IS-412) ───────────────────────── */

/**
 * The spells of one rank, each with Cast — which spends the rank's slot (a
 * focus point for a focus spell) and, for a prepared spell, marks it expended
 * — or, once expended, the toggle that marks it ready again (a slip of the
 * thumb is one press to take back). A cantrip is cast freely: no button.
 */
export function SpellList({ model, rows, hot, pool, expendable = false, note }) {
  const poolLeft = pool ? currentOf(model.resources[pool.path], pool.max) : null;
  // What the GM locked (the slots, or the list's rows) is shown, not pressed.
  const poolLocked = Boolean(pool && hot.isLocked?.(pool.path));
  return (
    <ul className="skl cs__spells">
      {rows.map((r) => {
        const name = rowName(r);
        const expended = expendable && r.fields?.expended === true;
        const marks = expendable && r.fields?.prepared === true;
        // Cast and Expended take each other's place in the row: whoever pressed
        // one is put on the other, not at the top of the page (#1754).
        const send = async (e, ops) => {
          const row = e.currentTarget.closest("li");
          if (await hot.apply(ops)) focusIfLost(() => row?.querySelector("button"));
        };
        const cast = (e) => {
          const ops = [];
          if (marks) ops.push({ path: r.field, row: r.id, column: "expended", op: "set", value: true });
          if (pool) ops.push({ path: pool.path, op: "add", value: -1 });
          if (ops.length) send(e, ops);
        };
        const ready = (e) => {
          if (hot.busy || rowLocked) return;
          const ops = [{ path: r.field, row: r.id, column: "expended", op: "set", value: false }];
          if (pool && poolLeft < pool.max) ops.push({ path: pool.path, op: "add", value: 1 });
          send(e, ops);
        };
        const empty = pool && !(poolLeft > 0);
        const rowLocked = Boolean(hot.isLocked?.(r.field));
        const off = poolLocked || (marks && rowLocked) ? "Locked by the GM." : empty ? pool.empty : undefined;
        return (
          <li key={r.id}>
            <span className="n">
              {name}
              {r.gone && (
                <>
                  {" "}
                  <GoneChip />
                </>
              )}
              {note && note(r) && note(r) !== EXPENDED ? <span className="rem"> {note(r)}</span> : null}
            </span>
            <span>
              {expended ? (
                <button
                  type="button"
                  className="linkish cs__expended"
                  aria-pressed="true"
                  aria-label={`${name}: ${EXPENDED}. Mark it ready`}
                  aria-disabled={hot.busy || rowLocked || undefined}
                  onClick={ready}
                >
                  {EXPENDED}
                </button>
              ) : pool || marks ? (
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={`${CAST} ${name}`}
                  why={off}
                  busy={hot.busy}
                  onClick={cast}
                >
                  {CAST}
                </Button>
              ) : null}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

/** Which pool a spell of *rank* spends from, as `{path, max, empty}`. */
export function slotPool(model, rank, word) {
  for (const path of [`slots.${rank}.left`, `spell_slots.${rank}`]) {
    if (!model.specs.has(path) || model.absent.has(path)) continue;
    const max = model.value(`${path}.max`);
    if (typeof max === "number" && max > 0) return { path, max, empty: `No ${word.toLowerCase()} ${rank} slots left.` };
  }
  const pact = "pact_slots";
  if (model.specs.has(pact) && !model.absent.has(pact)) {
    const max = model.value(`${pact}.max`);
    if (typeof max === "number" && max > 0) return { path: pact, max, empty: "No Pact Magic slots left." };
  }
  return null;
}

/** The focus pool a focus spell spends, as `{path, max, empty}`. */
export function focusPool(model) {
  const path = "focus";
  if (!model.specs.has(path) || model.absent.has(path)) return null;
  const max = model.value(`${path}.max`);
  return typeof max === "number" && max > 0 ? { path, max, empty: "No focus points left." } : null;
}


/* ── Conditions (IS-413) ──────────────────────────────────────────────────── */

const byName = (a, b) => a.name.localeCompare(b.name);

/** The conditions on a sheet now, from the hot half: `[{slug, name, value, until}]`. */
export function conditionsOf(model) {
  const raw = model.resources?.conditions;
  if (!raw || typeof raw !== "object") return [];
  return Object.entries(raw)
    .map(([slug, c]) => {
      const cond = c && typeof c === "object" ? c : { value: c };
      return {
        slug,
        name: cond.ref?.name ?? conditionName(slug),
        value: typeof cond.value === "number" ? cond.value : null,
        until: typeof cond.until === "string" ? cond.until : null,
      };
    })
    .sort(byName);
}

/**
 * Conditions as chips, beside the hit points: "Frightened 1" with − and +,
 * "Off-guard until the start of your turn" with its way off, and Add a
 * condition. The penalties are the server's: every derivation shows them.
 */
export function Conditions({ model, hot }) {
  const addButton = useRef(null);
  const [adding, setAdding] = useState(false);
  const list = conditionsOf(model);
  if (!list.length && !hot) return null;
  // The GM's lock on the conditions: shown, and nothing to press.
  const locked = Boolean(hot?.isLocked?.("conditions"));
  const can = hot && !locked;
  // A press while a write is on its way does nothing. The buttons stay
  // focusable meanwhile: a disabled one drops the keyboard (#1754).
  const send = async (op) => {
    if (hot.busy) return;
    // A condition that went took its buttons with it.
    if (await hot.apply([op])) focusIfLost(() => addButton.current);
  };
  const step = (c, by) => send({ path: `conditions.${c.slug}`, op: "add", value: by });
  return (
    <div className="cs__conds">
      <h3 className="sr-only">Conditions</h3>
      <div className="cs__condrow">
        {list.map((c) => (
          <span key={c.slug} className="cs__condunit">
            <Chip kind={c.value !== null ? "warn" : "default"} className="cs__cond">
              {c.name}
              {c.value !== null ? ` ${plain(c.value)}` : ""}
              {c.until && <span className="rem"> until {c.until}</span>}
            </Chip>
            {can && c.value !== null && (
              <span className="cs__stepper">
                <button
                  type="button"
                  className="linkish cs__condbtn"
                  aria-label={c.value <= 1 ? `Remove ${c.name}` : `${c.name}: lower to ${plain(c.value - 1)}`}
                  aria-disabled={hot.busy || undefined}
                  onClick={() => step(c, -1)}
                >
                  −
                </button>
                <button
                  type="button"
                  className="linkish cs__condbtn"
                  aria-label={`${c.name}: raise to ${plain(c.value + 1)}`}
                  aria-disabled={hot.busy || undefined}
                  onClick={() => step(c, 1)}
                >
                  +
                </button>
              </span>
            )}
            {can && c.value === null && (
              <button
                type="button"
                className="linkish cs__condbtn"
                aria-label={`Remove ${c.name}`}
                aria-disabled={hot.busy || undefined}
                onClick={() => send({ path: `conditions.${c.slug}`, op: "set", value: null })}
              >
                <Icon name="close" />
              </button>
            )}
          </span>
        ))}
        {can && (
          <button ref={addButton} type="button" className="linkish cs__addcond" aria-label={ADD_A_CONDITION} onClick={() => setAdding(true)}>
            <Icon name="add" />
            <span aria-hidden="true">Condition</span>
          </button>
        )}
        {locked && list.length > 0 && <LockedChip />}
      </div>
      {can && adding && <AddCondition model={model} hot={hot} onClose={() => setAdding(false)} />}
    </div>
  );
}

const slugOf = (name) =>
  String(name)
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 60);

/**
 * Add a condition: one the definition knows (its modifiers name them), one
 * from the loaded content, or one typed by hand; a value for the kinds that
 * have one, and an optional "until".
 */
function AddCondition({ model, hot, onClose }) {
  const known = knownConditions(model.definition);
  const [found, setFound] = useState([]);
  const [name, setName] = useState("");
  const [value, setValue] = useState("1");
  const [until, setUntil] = useState("");
  const [problem, setProblem] = useState(null);
  const [find, setFind] = useState("");
  const valueRow = useRef(null);
  const campaignId = model.sheet.campaign_id;
  const sheetId = model.sheet.id;
  const canSearch = Boolean(model.sheet.access?.can_edit);
  useEffect(() => {
    if (!canSearch) return undefined;
    let live = true;
    fetchSheetPicker(campaignId, sheetId, { kind: "condition", limit: 50 })
      .then((r) => live && setFound(r?.results ?? []))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [campaignId, sheetId, canSearch]);

  const choices = [...known];
  for (const r of found) if (!choices.some((c) => c.name.toLowerCase() === r.name.toLowerCase())) choices.push({ slug: slugOf(r.name), name: r.name, valued: null, ref: r.entry_id });
  choices.sort(byName);
  const shownChoices = choices.filter((c) => c.name.toLowerCase().includes(find.trim().toLowerCase()));
  const picked = choices.find((c) => c.name.toLowerCase() === name.trim().toLowerCase()) ?? null;
  const valued = picked ? picked.valued !== false : true;

  const add = async () => {
    const slug = picked?.slug ?? slugOf(name);
    if (!slug) {
      setProblem("Name the condition.");
      return;
    }
    const n = Number(value);
    if (valued && value !== "" && (!Number.isInteger(n) || n < 0 || n > 99)) {
      setProblem("A condition’s value is a whole number from 0 to 99.");
      return;
    }
    const body = { value: valued && value !== "" ? n : null };
    if (until.trim()) body.until = until.trim();
    if (picked?.ref) body.ref = { entry_id: picked.ref };
    const answer = await hot.apply([{ path: `conditions.${slug}`, op: "set", value: body }]);
    if (answer) onClose();
  };

  return (
    <Modal
      open
      onClose={onClose}
      title={ADD_A_CONDITION}
      // A long list scrolls the dialog, not its buttons: Cancel and Add stay in view.
      stickyFoot
      actions={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" busy={hot.busy} why={!name.trim() ? "Name the condition first." : undefined} onClick={add}>
            Add {name.trim() ? (picked?.name ?? name.trim()) : "it"}
          </Button>
        </>
      }
    >
      {choices.length > 0 && (
        <Picker
          className="cs__condpick"
          label="Find a condition"
          query={find}
          onQuery={setFind}
          results={shownChoices.map((c) => ({ id: c.slug, name: c.name, kind: c.valued === true ? "Has a value" : "" }))}
          selected={picked?.slug}
          onSelect={(id) => {
            const chosen = choices.find((c) => c.slug === id);
            setName(chosen?.name ?? "");
            // A condition with a value goes on to its value.
            if (chosen && chosen.valued !== false) {
              setTimeout(() => valueRow.current?.querySelector('input[type="number"]')?.focus(), 0);
            }
          }}
        />
      )}
      <Field label="Condition" value={name} autoComplete="off" onChange={(e) => setName(e.target.value)} />
      <div className={cx("form__two")} ref={valueRow}>
        {valued && (
          <Field label="Value" type="number" inputMode="numeric" min={0} max={99} value={value} onChange={(e) => setValue(e.target.value)} />
        )}
        <Field label="Until (optional)" value={until} maxLength={100} placeholder="the start of your turn" onChange={(e) => setUntil(e.target.value)} />
      </div>
      {(problem || hot.error) && <InlineError>{problem ?? hot.error}</InlineError>}
    </Modal>
  );
}
