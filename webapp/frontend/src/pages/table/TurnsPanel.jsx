/**
 * Turns (#1553, D398 to D401; the drawing's `turnsPanel`, lane 4).
 *
 * The GM's order of play, opened from the table bar. Round and rows (initiative,
 * name, Hidden or Shown for anything that is not a character, Remove), the
 * current row marked in words as well as a fill, **Next turn** as the one
 * primary, Add from the shelf, Add a name, End the fight (asks first). Before a
 * fight: Start a fight. While Foundry runs the fight the panel is read only.
 *
 * The server owns the order (highest initiative first) and sends the whole
 * fight back from every write, so each answer replaces what is shown. Polled
 * while open, so a fight Foundry started turns up.
 *
 * A save replaces the whole fight, so writes go one after another, each made
 * from the answer to the one before: two initiatives typed quickly are both
 * kept (#1732). When another GM changed the fight first, the server refuses
 * the save, and the same edit is made again on the fight as it is now.
 */

import { useCallback, useId, useRef, useState } from "react";
import { Banner, Busy, Button, Field, Icon, Modal } from "../../ui/index.js";
import { usePoll } from "../../shell/usePoll.js";
import { endFight, fetchTurns, nextTurn, saveFight, startFight } from "../../api/turns.js";
import { rowPlace } from "../../utils/focusSoon.js";
import { displayTitle } from "./cardKinds.js";
import "./TurnsPanel.css";

const POLL_MS = 5000;

const newId = () =>
  globalThis.crypto?.randomUUID?.() ?? `e-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;

const TRIES = 3;
const canChange = (f) => Boolean(f?.active) && f.source !== "foundry";

/** The fight without that row. A turn that was theirs passes to the next. */
function without(f, id) {
  const at = f.entries.findIndex((e) => e.id === id);
  if (at < 0) return null;
  const entries = f.entries.filter((e) => e.id !== id);
  if (f.current !== id) return { ...f, entries };
  if (entries.length === 0) return { ...f, entries, current: null };
  const last = at === entries.length;
  return { ...f, entries, current: entries[last ? 0 : at].id, round: last ? f.round + 1 : f.round };
}

export function TurnsPanel({ sessionId, cards = [], onClose }) {
  const [fight, setFight] = useState(null); // null: not loaded yet
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [picking, setPicking] = useState(false);
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const [ending, setEnding] = useState(false);
  const addId = useId();

  const newest = useRef(null); // the fight as the server last sent it
  const chain = useRef(Promise.resolve());
  const waiting = useRef(0); // writes not answered yet
  const writes = useRef(0); // writes ever asked for
  const show = useCallback((f) => {
    newest.current = f ?? { active: false };
    setFight(newest.current);
  }, []);

  const load = useCallback(() => {
    if (waiting.current) return;
    const asked = writes.current;
    fetchTurns(sessionId)
      .then((f) => {
        setFailed(false);
        // Read before a write that has been asked for since: old news.
        if (asked === writes.current) show(f);
      })
      .catch(() => setFailed(true));
  }, [sessionId, show]);
  usePoll(load, POLL_MS);

  /* One write, after every write before it. `quiet` leaves the buttons alone:
     leaving an initiative by pressing Next turn must not take Next turn away
     under the pointer. */
  const run = (call, { quiet = false } = {}) => {
    waiting.current++;
    writes.current++;
    if (!quiet) setBusy(true);
    setError(null);
    const mine = chain.current.then(async () => {
      try {
        show(await call());
        return true;
      } catch (e) {
        setError(e?.message || "Wayside Table couldn’t save that. Nothing changed. Try again.");
        return false;
      } finally {
        waiting.current--;
        if (!quiet) setBusy(false);
      }
    });
    chain.current = mine;
    return mine;
  };

  /* An edit is a function from the fight to the fight, so it can be made on
     whatever the newest one is. Null: there is nothing to change. */
  const edit = (change, options) =>
    run(async () => {
      for (let tries = 1; ; tries++) {
        const was = newest.current;
        const next = canChange(was) ? change(was) : null;
        if (!next) return was;
        try {
          return await saveFight(sessionId, {
            entries: next.entries,
            round: next.round,
            current: next.current,
            expected_updated_at: was.updated_at,
          });
        } catch (e) {
          if (e?.status !== 409) throw e;
          const now = await fetchTurns(sessionId);
          show(now);
          // Refused for another reason, or changed again and again.
          if (!canChange(now) || now.updated_at === was.updated_at || tries === TRIES) throw e;
        }
      }
    }, options);

  const active = Boolean(fight?.active);
  const foundry = active && fight.source === "foundry";
  const entries = active ? fight.entries ?? [] : [];
  const change = (id, patch, options) =>
    edit((f) => {
      const now = f.entries.find((e) => e.id === id);
      if (!now || Object.keys(patch).every((k) => now[k] === patch[k])) return null;
      return { ...f, entries: f.entries.map((e) => (e.id === id ? { ...e, ...patch } : e)) };
    }, options);

  const setInitiative = (entry, raw) => {
    const text = raw.trim();
    const value = text === "" ? null : Number(text);
    if (value !== null && !Number.isFinite(value)) return;
    if (value === entry.initiative && !waiting.current) return;
    change(entry.id, { initiative: value }, { quiet: true });
  };

  const add = (nameOf, kind) => {
    // A creature from the shelf starts Hidden: its name reaches the screen
    // only when the GM shows it (D399; the rc3 test saw a name on the TV for
    // the seconds before Hidden was pressed). A name typed in starts Shown.
    const row = { id: newId(), name: nameOf, initiative: null, hidden: kind === "creature", kind };
    return edit((f) => ({ ...f, entries: [...f.entries, row] }));
  };

  const addName = async (e) => {
    e.preventDefault();
    const text = name.trim();
    if (!text) return;
    if (await add(text, "name")) {
      setName("");
      setNaming(false);
    }
  };

  const remove = async (entry, button) => {
    const moveOn = rowPlace(button, addId);
    if (await edit((f) => without(f, entry.id))) moveOn();
  };

  const confirmEnd = async () => {
    await run(() => endFight(sessionId));
    setEnding(false);
  };

  let body;
  if (fight === null) {
    body = failed ? (
      <p className="stale stale--block" role="status">
        <Icon name="warning" /> Wayside Table couldn’t load the turns. It’s trying again.
      </p>
    ) : (
      <Busy>Loading…</Busy>
    );
  } else if (!active) {
    body = (
      <div className="tt">
        <p className="muted tt__none">No fight is running.</p>
        <div className="row-wrap">
          <Button variant="primary" busy={busy} onClick={() => run(() => startFight(sessionId))}>
            Start a fight
          </Button>
        </div>
        <p className="form__hint tt__none">Adds the party. Add creatures from the shelf after.</p>
      </div>
    );
  } else {
    const shelfNames = cards.map((c) => displayTitle(c));
    body = (
      <div className="tt">
        <div className="spread tt__head">
          <h3 className="tt__title">
            <Icon name="party" /> Round {fight.round}
          </h3>
          {!foundry && (
            <Button variant="primary" busy={busy} onClick={() => run(() => nextTurn(sessionId))}>
              Next turn
            </Button>
          )}
        </div>
        {foundry && <p className="muted tt__none">Foundry is running this fight.</p>}
        {entries.length === 0 ? (
          <p className="faint tt__none">Nobody is in the fight yet.</p>
        ) : (
          <ol className="tt__list" aria-label="Turn order">
            {entries.map((e) => {
              const on = e.id === fight.current;
              return (
                <li key={e.id} className={`tt__row${on ? " tt__row--on" : ""}`} aria-current={on ? "true" : undefined}>
                  {foundry ? (
                    <span className="tt__init tt__init--ro">{e.initiative ?? "–"}</span>
                  ) : (
                    <input
                      className="field tt__init"
                      key={`${e.id}:${e.initiative ?? ""}`}
                      defaultValue={e.initiative ?? ""}
                      inputMode="numeric"
                      aria-label={`Initiative for ${e.name}`}
                      onBlur={(ev) => setInitiative(e, ev.target.value)}
                      onKeyDown={(ev) => ev.key === "Enter" && ev.currentTarget.blur()}
                    />
                  )}
                  <span className="tt__n">
                    {on && <span className="sr-only">Current turn: </span>}
                    {e.name}
                    {on && (
                      <span className="tt__now" aria-hidden="true">
                        {" "}
                        · now
                      </span>
                    )}
                  </span>
                  {e.kind !== "character" &&
                    (foundry ? (
                      <span className="tag">
                        {e.hidden ? "Hidden" : e.name_hidden ? "Name hidden" : "Shown"}
                      </span>
                    ) : (
                      <Button
                        size="sm"
                        variant="ghost"
                        className="tt__btn"
                        aria-pressed={e.hidden}
                        aria-label={`Hidden from the screen: ${e.name}`}
                        disabled={busy}
                        onClick={() => change(e.id, { hidden: !e.hidden })}
                      >
                        <Icon name={e.hidden ? "gm-only" : "look-up"} /> {e.hidden ? "Hidden" : "Shown"}
                      </Button>
                    ))}
                  {!foundry && (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="tt__btn"
                      aria-label={`Remove ${e.name}`}
                      disabled={busy}
                      data-rowact="remove"
                      onClick={(ev) => remove(e, ev.currentTarget)}
                    >
                      Remove
                    </Button>
                  )}
                </li>
              );
            })}
          </ol>
        )}
        {!foundry && (
          <>
            <div className="row-wrap">
              <Button id={addId} className="tt__btn" aria-expanded={picking} onClick={() => setPicking((v) => !v)}>
                <Icon name="add" /> Add from the shelf
              </Button>
              <Button className="tt__btn" variant="ghost" aria-expanded={naming} onClick={() => setNaming((v) => !v)}>
                Add a name
              </Button>
              <span className="grow" />
              <Button className="tt__btn" variant="ghost" onClick={() => setEnding(true)}>
                End the fight
              </Button>
            </div>
            {picking &&
              (shelfNames.length === 0 ? (
                <p className="faint tt__none">Nothing on the shelf to add.</p>
              ) : (
                <ul className="tt__pick" aria-label="Shelf cards">
                  {shelfNames.map((n, i) => (
                    <li key={cards[i].id}>
                      <Button className="tt__btn" size="sm" disabled={busy} onClick={() => add(n, "creature")}>
                        <Icon name="add" /> {n}
                      </Button>
                    </li>
                  ))}
                </ul>
              ))}
            {naming && (
              <form className="row-wrap tt__name" onSubmit={addName} noValidate>
                <Field label="Name" value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" />
                <Button type="submit" busy={busy} why={name.trim() ? undefined : "Type a name."}>
                  Add
                </Button>
              </form>
            )}
          </>
        )}
      </div>
    );
  }

  return (
    <>
      <Modal open={!ending} onClose={onClose} title="Turns" actions={<Button onClick={onClose}>Done</Button>}>
        {error && (
          <Banner kind="warn" title="That didn’t go through">
            {error}
          </Banner>
        )}
        {body}
      </Modal>
      <Modal
        open={ending}
        tier="confirm"
        title="End the fight?"
        consequence="The order and the round are cleared. Players and the screen stop seeing turns."
        confirmLabel="End the fight"
        busy={busy}
        onConfirm={confirmEnd}
        onClose={() => setEnding(false)}
      />
    </>
  );
}
