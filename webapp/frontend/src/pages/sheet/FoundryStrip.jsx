/**
 * The Foundry strip on a character's sheet (#1249, D367, D369). Contract:
 * `docs/design/foundry-sheets.md`, sections 2 to 5.
 *
 * **Absent, not greyed (D36).** Nothing is drawn unless the server says the
 * campaign has a paired pf2e world (`available`) and the reader may use it (its
 * player, a GM). Then, by `state`:
 *
 *  - `none`     the character is not in Foundry: **Send to Foundry** makes it.
 *  - `pending`  it is linked on Members and nobody has chosen yet: the choice
 *               card, with the preview of what would change either way.
 *  - `linked`   "In Foundry", when it was last heard from, **Send again**. A
 *               new sheet version goes by itself (#1464); the button forces it.
 *  - `differs`  as `linked`, and the banner "Foundry's build differs" with
 *               **See what's different** and **Update from Foundry**. With
 *               `held`, a change made here is waiting for that (D374).
 *
 * An old module reads as one line, "Update the Wayside Table module in Foundry to
 * send characters." No button.
 *
 * Wording is in `SAYS`, in one place: it is proposed (Wording Review part "al").
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Banner, Button, InlineError } from "../../ui/index.js";
import {
  chooseCharacterSource,
  fetchCharacterDiff,
  fetchPageFoundrySheet,
  sendCharacter,
  updateFromFoundry,
} from "../../api/foundry.js";
import { agoText } from "../discussions/talk.js";

/** Which line says who keeps the character's play values up to date. */
function whoKeeps(state) {
  if (state.in_world === false) return "notInWorld";
  if (state.watched === false) return "notWatched";
  return state.connected ? "controlsLocked" : "controlsClosed";
}

export const SAYS = {
  send: "Send to Foundry",
  sendSub: "Adds this character to the Foundry world.",
  sendAgain: "Send again",
  // D374: a change made here waits while Foundry has changes nobody has looked at.
  held: "Waiting: Foundry has changes to look at first.",
  recommended: "Recommended.",
  sending: "Sending…",
  sent: "Sent to Foundry.",
  // #1447 follow-up: a send with nothing new says so, rather than "Sent".
  unchanged: "Foundry already has this.",
  waiting: "Waiting for Foundry. It goes when a GM opens the world.",
  failed: (error) => `Foundry couldn’t take it: ${error}`,
  retry: "Try again",
  // #1747: the page looked for 30 s and stopped.
  noAnswer: "Foundry hasn’t answered yet.",
  checkAgain: "Check again",
  inFoundry: (name) => (name ? `In Foundry as ${name}` : "In Foundry"),
  heard: (when) => `From Foundry, ${when}`,
  oldModule: "Update the Wayside Table module in Foundry to send characters.",
  // Wording Review ao-007 (owner, 2026-11-23).
  chooseTitle: (name) =>
    `${name || "This character"} is in Foundry as well, and the 2 versions may differ. Which version should Wayside Table use?`,
  useMine: "Keep Wayside Table’s",
  useMineHelp: "Update Foundry to match.",
  useTheirs: "Keep Foundry’s",
  useTheirsHelp: "Update this sheet to match. The old sheet is kept as a version you can put back.",
  makeFromFoundry: "Make this character’s sheet from Foundry’s",
  willChange: "Foundry will change:",
  asOf: (when) => `As of ${when}, the last time Foundry was open.`,
  differs: "Foundry’s build differs",
  seeDiff: "See what’s different",
  hideDiff: "Hide what’s different",
  update: "Update from Foundry",
  updating: "Updating…",
  updated: "Updated from Foundry.",
  notHeard: "Foundry hasn’t reported this character yet. Open the world and look again.",
  controlsLocked: "Foundry keeps this up to date.",
  // #1776: linked, but Foundry isn't keeping this one up to date.
  notInWorld: "This character isn’t in the Foundry world anymore. You can keep their hit points and spells up to date here.",
  notWatched: "Foundry keeps 20 characters up to date at a time, and this isn’t one of them. You can keep their hit points and spells up to date here.",
  controlsClosed: "Foundry will replace this when the world opens.",
  confirm: "Use this version",
  cancel: "Cancel",
  // #1440: what the first-link preview leaves out, and why.
  notes: {
    abilities: "Ability scores stay as they are in Foundry.",
    kept: (what) => `Foundry keeps its own ${what}.`,
    kept_items: "Anything only Foundry has stays there.",
  },
  // #1440: what a send couldn't take.
  notSent: (names) => `Not found in Foundry’s compendium, so not sent: ${names}.`,
  // #1399: a D&D send. D371: what was found only in the other rules edition;
  // D372: the levels whose hit points were the class's average.
  otherEdition: (rules, names) => `Found only in the ${rules} rules, and sent from there: ${names}.`,
  hpAverage: (levels) =>
    levels.length === 1
      ? `Hit points for level ${levels[0]} used the class average.`
      : `Hit points for levels ${levels.slice(0, -1).join(", ")} and ${levels.at(-1)} used the class average.`,
  // #1770: the sheet has one class, so how the levels are shared stays Foundry's.
  multiclass: "This character has more than one class in Foundry. Set the class levels and hit points there.",
  // #1528: a Honey Heist hat that is none of the system's hats stays here.
  hatNotSent: (hat) => `Foundry has no hat called “${hat}”, so the hat wasn’t sent. It stays in Wayside Table.`,
};

const SINGLE_WORDS = { ancestry: "ancestry", heritage: "heritage", background: "background", class: "class", deity: "deity", species: "species" };

/** A note key from the server, as a person reads it; unknown keys say nothing. */
export function noteText(key) {
  if (key === "abilities" || key === "kept_items") return SAYS.notes[key];
  const m = /^kept:(\w+)$/.exec(String(key));
  return m && SINGLE_WORDS[m[1]] ? SAYS.notes.kept(SINGLE_WORDS[m[1]]) : "";
}

export const POLL_MS = 2000;
export const POLL_FOR_MS = 30000;

/** One line of a diff, as a person reads it. */
export function lineText(line) {
  if (line.kind === "value") {
    const path = String(line.path);
    const show = /\.rank$/.test(path) ? rankOf : /\.save_prof$/.test(path) ? saveOf : /^skills\.\w+\.prof$/.test(path) ? profOf : shown;
    return `${labelOf(line.path)}: ${show(line.from)} → ${show(line.to)}`;
  }
  if (line.kind === "added") return `${listOf(line.field)} added: ${line.name}`;
  if (line.kind === "removed") return `${listOf(line.field)} removed: ${line.name}`;
  if (line.kind === "changed") return `${listOf(line.field)} changed: ${line.name}`;
  if (line.kind === "lore") return `Lore ${line.name}: ${shown(line.from)} → ${shown(line.to)}`;
  return "";
}
const shown = (v) => (v === null || v === undefined ? "none" : Array.isArray(v) ? v.join(", ") : String(v));
const RANKS = ["Untrained", "Trained", "Expert", "Master", "Legendary"];
const rankOf = (v) => (Number.isInteger(v) && RANKS[v] ? RANKS[v] : shown(v));
// D&D 5e (#1399): a save is proficient or not; a skill none, proficient or expertise.
const saveOf = (v) => (v === true ? "Proficient" : v === false ? "Not proficient" : shown(v));
const PROFS = { none: "None", proficient: "Proficient", expertise: "Expertise" };
const profOf = (v) => PROFS[v] ?? shown(v);
const ABILITY_WORDS = { str: "Strength", dex: "Dexterity", con: "Constitution", int: "Intelligence", wis: "Wisdom", cha: "Charisma" };
const PROFICIENCY_WORDS = {
  unarmored: "Unarmored defense",
  light: "Light armor",
  medium: "Medium armor",
  heavy: "Heavy armor",
  simple: "Simple weapons",
  martial: "Martial weapons",
  advanced: "Advanced weapons",
  unarmed: "Unarmed attacks",
};
const LABELS = {
  kind: "Kind of bear",
  role: "Role in the heist",
  "ancestry.hp": "Ancestry hit points",
  "class.hp": "Class hit points",
  "class.key_attribute": "Key attribute",
  "speed.base": "Speed",
  "class_dc.rank": "Class DC",
  "perception.rank": "Perception",
};
const labelOf = (path) => {
  const p = String(path);
  if (LABELS[p]) return LABELS[p];
  let m = /^abilities\.(\w+)\.(mod|partial|score|save_prof)$/.exec(p);
  if (m && ABILITY_WORDS[m[1]]) {
    if (m[2] === "partial") return `${ABILITY_WORDS[m[1]]} (partial boost)`;
    if (m[2] === "save_prof") return `${ABILITY_WORDS[m[1]]} saving throw`;
    return ABILITY_WORDS[m[1]];
  }
  m = /^skills\.(\w+)\.prof$/.exec(p);
  if (m) return m[1].replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
  m = /^proficiency\.(\w+)\.rank$/.exec(p);
  if (m) return PROFICIENCY_WORDS[m[1]] ?? `${m[1].replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase())} proficiency`;
  m = /^(skills|saves)\.(\w+)\.rank$/.exec(p);
  if (m) {
    const name = m[2].replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
    return m[1] === "saves" ? `${name} save` : name;
  }
  return p
    .replace(/\.(mod|rank)$/, "")
    .replace(/[._]/g, " ")
    .replace(/^\w/, (c) => c.toUpperCase());
};
const LISTS = { feats: "Feats", class_features: "Class features", inventory: "Items", spells: "Spells", cantrips: "Cantrips", focus_spells: "Focus spells", class: "Class", species: "Species", background: "Background" };
const listOf = (field) => LISTS[field] ?? "Rows";

/**
 * The server's answer for this page, kept fresh: read on mount, read again
 * after an action, and polled every 2 s (for 30 s) while a send is waiting.
 * `state` is null until the first answer; `{available: false}` draws nothing.
 * `gaveUp` is true once the 30 s passed with the send still waiting;
 * `checkAgain` looks for another 30 s. A read that gets no answer keeps what
 * was there (#1747), so an error and its Try again stay on the page.
 */
export function useFoundrySheet(campaignId, entryId, enabled = true) {
  const [state, setState] = useState(null);
  const [gaveUp, setGaveUp] = useState(false);
  const alive = useRef(true);
  const timer = useRef(null);

  const read = useCallback(async () => {
    try {
      const answer = await fetchPageFoundrySheet(campaignId, entryId);
      if (alive.current) {
        setState(answer);
        if (!answer?.waiting) setGaveUp(false);
      }
      return answer;
    } catch (err) {
      const refused = err?.status >= 400 && err.status < 500;
      if (alive.current) setState((was) => (was && !refused ? was : { available: false }));
      return null;
    }
  }, [campaignId, entryId]);

  useEffect(() => {
    alive.current = true;
    if (enabled && campaignId && entryId) {
      fetchPageFoundrySheet(campaignId, entryId)
        .then((answer) => alive.current && setState(answer))
        .catch(() => alive.current && setState({ available: false }));
    }
    return () => {
      alive.current = false;
      clearTimeout(timer.current);
    };
  }, [enabled, campaignId, entryId]);

  // While a send is queued, look again every 2 s for 30 s.
  const waiting = Boolean(state?.waiting);
  useEffect(() => {
    if (!waiting || gaveUp) return undefined;
    let spent = 0;
    const tick = () => {
      timer.current = setTimeout(async () => {
        spent += POLL_MS;
        await read();
        if (!alive.current) return;
        if (spent < POLL_FOR_MS) tick();
        else setGaveUp(true);
      }, POLL_MS);
    };
    tick();
    return () => clearTimeout(timer.current);
  }, [waiting, gaveUp, read]);

  const checkAgain = useCallback(async () => {
    setGaveUp(false);
    await read();
  }, [read]);

  return { state, reload: read, gaveUp: waiting && gaveUp, checkAgain };
}

function Diff({ lines }) {
  if (!lines?.length) return null;
  return (
    <ul className="cs-foundry__diff">
      {lines.map((line, i) => (
        <li key={i}>{lineText(line)}</li>
      ))}
    </ul>
  );
}

function Choice({ campaignId, state, version, onDone, onSheet, name }) {
  const id = state.character_id;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [preview, setPreview] = useState(null); // {choice, lines, summary}
  const noSheet = state.has_sheet === false;

  async function look(choice) {
    setBusy(true);
    setError(null);
    try {
      const answer = await chooseCharacterSource(campaignId, id, { choice, confirm: false, expected_version: version });
      setPreview({ choice, answer });
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      const answer = await chooseCharacterSource(campaignId, id, {
        choice: preview.choice,
        confirm: true,
        expected_version: version,
      });
      if (answer?.sheet) onSheet?.(answer);
      setPreview(null);
      await onDone();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="cs-foundry__choice">
      <p className="cs-foundry__lead">{SAYS.chooseTitle(name)}</p>
      {state.observed_at ? <p className="cs-foundry__fine">{SAYS.asOf(agoText(state.observed_at))}</p> : null}
      {preview ? (
        <>
          <p>{preview.choice === "quest_board" ? SAYS.willChange : SAYS.useTheirsHelp}</p>
          {preview.choice === "quest_board" ? (
            <>
              <Diff lines={preview.answer.lines} />
              {(preview.answer.notes ?? []).map(noteText).filter(Boolean).map((text) => (
                <p key={text} className="cs-foundry__fine">
                  {text}
                </p>
              ))}
            </>
          ) : (
            <Diff lines={(preview.answer.changes ?? []).map((c) => ({ kind: "value", path: c.path, from: c.from, to: c.to }))} />
          )}
          <span className="row-wrap">
            <Button variant="primary" onClick={confirm} disabled={busy}>
              {SAYS.confirm}
            </Button>
            <Button variant="quiet" onClick={() => setPreview(null)} disabled={busy}>
              {SAYS.cancel}
            </Button>
          </span>
        </>
      ) : (
        <div className="cs-foundry__options">
          {/* D374: Foundry is the source of truth, so its version comes first and is the recommended one. */}
          <div>
            <Button variant="primary" onClick={() => look("foundry")} disabled={busy}>
              {noSheet ? SAYS.makeFromFoundry : SAYS.useTheirs}
            </Button>
            {noSheet ? null : (
              <p className="cs-foundry__fine">
                <strong>{SAYS.recommended}</strong> {SAYS.useTheirsHelp}
              </p>
            )}
          </div>
          {noSheet ? null : (
            <div>
              <Button variant="secondary" onClick={() => look("quest_board")} disabled={busy}>
                {SAYS.useMine}
              </Button>
              <p className="cs-foundry__fine">{SAYS.useMineHelp}</p>
            </div>
          )}
        </div>
      )}
      {error ? <InlineError>{error}</InlineError> : null}
    </div>
  );
}

/**
 * `version` is the sheet's version, for the saves that need it; `onSheet` takes
 * the sheet an Update from Foundry or a choice made (a new version) so the page
 * shows it without a reload.
 */
export function FoundryStrip({ campaignId, entryId, enabled = true, version, onSheet, foundry, name }) {
  const own = useFoundrySheet(campaignId, entryId, enabled && !foundry);
  const { state, reload, gaveUp, checkAgain } = foundry ?? own;
  const [busy, setBusy] = useState(null);
  // {action, text, again}: what failed, so Try again repeats that and not a
  // send (#1747). `again` is false when repeating it can't be right.
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [diff, setDiff] = useState(null);

  if (!state || state.available === false) return null;
  const id = state.character_id;

  async function send() {
    setBusy("send");
    setError(null);
    setNotice(null);
    try {
      const out = await sendCharacter(campaignId, id, {});
      setNotice(out.delivery === "unchanged" ? SAYS.unchanged : out.delivery === "waiting" ? SAYS.waiting : SAYS.sending);
      await reload();
    } catch (err) {
      setError({ action: "send", text: err.message, again: true });
    } finally {
      setBusy(null);
    }
  }

  async function seeDiff() {
    if (diff) return setDiff(null);
    setBusy("diff");
    setError(null);
    try {
      setDiff(await fetchCharacterDiff(campaignId, id));
    } catch (err) {
      setError({ action: "diff", text: err.message, again: true });
    } finally {
      setBusy(null);
    }
  }

  async function update() {
    setBusy("update");
    setError(null);
    try {
      const out = await updateFromFoundry(campaignId, id, {
        confirm: true,
        expected_version: version ?? null,
        expected_hash: diff?.hash ?? null,
      });
      if (out?.sheet) onSheet?.(out);
      setDiff(null);
      setNotice(SAYS.updated);
      await reload();
    } catch (err) {
      // Refused because something moved: the list on the page is out of date,
      // and taking Foundry's build again unseen is not a retry.
      if (err.status === 409) setDiff(null);
      setError({ action: "update", text: err.message, again: err.status !== 409 });
      await reload();
    } finally {
      setBusy(null);
    }
  }

  if (state.old_module) {
    return <p className="cs-foundry cs-foundry__fine">{SAYS.oldModule}</p>;
  }

  if (state.state === "pending") {
    return (
      <section className="cs-foundry" aria-label="Foundry">
        <Choice campaignId={campaignId} state={state} version={version} onDone={reload} onSheet={onSheet} name={name} />
      </section>
    );
  }

  const linked = state.state === "linked" || state.state === "differs";
  const notSent = (state.report ?? []).filter((r) => r.kind === "skipped" && r.name).map((r) => r.name);
  const otherEdition = (state.report ?? []).find((r) => r.kind === "other_edition" && Array.isArray(r.names) && r.names.length);
  const hpAverage = (state.report ?? []).find((r) => r.kind === "hp_average" && Array.isArray(r.levels) && r.levels.length);
  const multiclass = (state.report ?? []).some((r) => r.kind === "multiclass");
  const held = linked && state.state === "differs" && Boolean(state.held);
  const hatNotSent = (state.report ?? []).find((r) => r.kind === "hat_not_sent" && r.text);
  const actions = { send, diff: seeDiff, update };
  const canRepeat = error?.again && (error.action === "send" ? state.can_send : state.state === "differs");
  const sendLabel = busy === "send" || (state.waiting && !gaveUp) ? SAYS.sending : linked ? SAYS.sendAgain : SAYS.send;
  return (
    <section className="cs-foundry" aria-label="Foundry">
      <div className="row-wrap cs-foundry__row">
        {linked ? (
          <span className="cs-foundry__status">
            {SAYS.inFoundry(null)}
            {state.play_at ? ` · ${SAYS.heard(agoText(state.play_at))}` : ""}
          </span>
        ) : null}
        {state.can_send ? (
          <Button variant={linked ? "quiet" : "secondary"} onClick={send} disabled={busy === "send" || state.waiting}>
            {sendLabel}
          </Button>
        ) : null}
        {!linked && state.can_send ? <span className="cs-foundry__fine">{SAYS.sendSub}</span> : null}
      </div>
      {linked ? <p className="cs-foundry__fine">{SAYS[whoKeeps(state)]}</p> : null}
      {state.waiting && !busy && !state.connected ? <p className="cs-foundry__fine">{SAYS.waiting}</p> : null}
      {gaveUp && !busy ? (
        <p role="status" className="cs-foundry__fine">
          {state.connected ? `${SAYS.noAnswer} ` : null}
          <Button variant="quiet" onClick={checkAgain}>
            {SAYS.checkAgain}
          </Button>
        </p>
      ) : null}
      {held ? <p className="cs-foundry__fine">{SAYS.held}</p> : null}
      {linked && notSent.length ? <p className="cs-foundry__fine">{SAYS.notSent(notSent.join(", "))}</p> : null}
      {linked && otherEdition ? <p className="cs-foundry__fine">{SAYS.otherEdition(otherEdition.rules, otherEdition.names.join(", "))}</p> : null}
      {linked && hpAverage ? <p className="cs-foundry__fine">{SAYS.hpAverage(hpAverage.levels)}</p> : null}
      {linked && multiclass ? <p className="cs-foundry__fine">{SAYS.multiclass}</p> : null}
      {linked && hatNotSent ? <p className="cs-foundry__fine">{SAYS.hatNotSent(hatNotSent.text)}</p> : null}
      {notice && !state.waiting ? (
        <p role="status" className="cs-foundry__fine">
          {notice}
        </p>
      ) : null}
      {state.state === "differs" ? (
        <Banner
          kind="warn"
          title={SAYS.differs}
          actions={
            <>
              <Button variant="quiet" onClick={seeDiff} disabled={busy === "diff"}>
                {diff ? SAYS.hideDiff : SAYS.seeDiff}
              </Button>
              <Button variant="primary" onClick={update} disabled={busy === "update"}>
                {busy === "update" ? SAYS.updating : SAYS.update}
              </Button>
            </>
          }
        >
          {(state.differs?.summary ?? []).join(" · ")}
        </Banner>
      ) : null}
      {diff ? <Diff lines={diff.lines} /> : null}
      {error ? (
        <InlineError>
          {error.text}
          {canRepeat ? (
            <>
              {" "}
              <Button variant="quiet" onClick={actions[error.action]} disabled={Boolean(busy)}>
                {SAYS.retry}
              </Button>
            </>
          ) : null}
        </InlineError>
      ) : null}
    </section>
  );
}
