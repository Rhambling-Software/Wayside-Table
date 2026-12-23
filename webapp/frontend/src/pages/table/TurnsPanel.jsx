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
 */

import { useCallback, useState } from "react";
import { Banner, Busy, Button, Field, Icon, Modal } from "../../ui/index.js";
import { usePoll } from "../../shell/usePoll.js";
import { endFight, fetchTurns, nextTurn, saveFight, startFight } from "../../api/turns.js";
import { displayTitle } from "./cardKinds.js";
import "./TurnsPanel.css";

const POLL_MS = 5000;

const newId = () =>
  globalThis.crypto?.randomUUID?.() ?? `e-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;

export function TurnsPanel({ sessionId, cards = [], onClose }) {
  const [fight, setFight] = useState(null); // null: not loaded yet
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [picking, setPicking] = useState(false);
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const [ending, setEnding] = useState(false);

  const load = useCallback(() => {
    if (busy) return;
    fetchTurns(sessionId)
      .then((f) => {
        setFight(f ?? { active: false });
        setFailed(false);
      })
      .catch(() => setFailed(true));
  }, [sessionId, busy]);
  usePoll(load, POLL_MS);

  const run = async (call) => {
    setBusy(true);
    setError(null);
    try {
      const f = await call();
      setFight(f ?? { active: false });
      return true;
    } catch (e) {
      setError(e?.message || "Quest Board couldn’t save that. Nothing changed. Try again.");
      return false;
    } finally {
      setBusy(false);
    }
  };

  const active = Boolean(fight?.active);
  const foundry = active && fight.source === "foundry";
  const entries = active ? fight.entries ?? [] : [];
  const save = (next) => run(() => saveFight(sessionId, { entries: next, round: fight.round, current: fight.current }));
  const change = (id, patch) => save(entries.map((e) => (e.id === id ? { ...e, ...patch } : e)));

  const setInitiative = (entry, raw) => {
    const text = raw.trim();
    const value = text === "" ? null : Number(text);
    if (value !== null && !Number.isFinite(value)) return;
    if (value === entry.initiative) return;
    change(entry.id, { initiative: value });
  };

  const add = async (nameOf, kind) => {
    // A creature from the shelf starts Hidden: its name reaches the screen
    // only when the GM shows it (D399; the rc3 test saw a name on the TV for
    // the seconds before Hidden was pressed). A name typed in starts Shown.
    const ok = await save([
      ...entries,
      { id: newId(), name: nameOf, initiative: null, hidden: kind === "creature", kind },
    ]);
    return ok;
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

  const remove = (entry) => save(entries.filter((e) => e.id !== entry.id));

  const confirmEnd = async () => {
    setBusy(true);
    setError(null);
    try {
      await endFight(sessionId);
      setFight({ active: false });
      setEnding(false);
    } catch (e) {
      setError(e?.message || "Quest Board couldn’t end the fight. Try again.");
      setEnding(false);
    }
    setBusy(false);
  };

  let body;
  if (fight === null) {
    body = failed ? (
      <p className="stale stale--block" role="status">
        <Icon name="warning" /> Quest Board couldn’t load the turns. It’s trying again.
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
                        aria-label={`${e.hidden ? "Hidden from the screen" : "Shown on the screen"}: ${e.name}`}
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
                      onClick={() => remove(e)}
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
              <Button className="tt__btn" aria-expanded={picking} onClick={() => setPicking((v) => !v)}>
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
