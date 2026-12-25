/**
 * SendToFoundry (#9, D343 to D345; IS-277, IS-285): the GM's button that sends
 * one thing to the campaign's Foundry world as an actor, or, for a wiki page
 * that is neither an NPC nor a creature, as a journal (#13, D362: the server
 * chooses from the page's type; `journal` only changes the sub-line).
 *
 * It is used in three places, each with a `sourceType` and `sourceId`:
 * a conjured NPC (`generation_result`, `sourceIndex` its place in the run), an
 * NPC or creature's wiki page (`lore_entry`) and a rules-library creature
 * (`reference_entry`).
 *
 * **Absent, not greyed (D36).** Nothing is drawn unless the campaign's world is
 * paired and its system is the campaign's (`world` set, no
 * `world_system_mismatch`, and the server's `can_send`, which also knows whether
 * the game system has an adapter). A journal needs only the paired world
 * (`can_send_journal`). `useFoundryReady` reads that once; a caller with
 * several buttons on screen passes the answer down as `ready` so they do not
 * each ask.
 *
 * **States.** `push-status` on mount says where the source stands. Pressing
 * posts the push; while it is queued or sent `push-status` is read every 2 s
 * for 30 s. Then: sending, done, waiting (no GM has the world open, or still
 * queued after 30 s; no button, so nothing can be resent from here), failed
 * (with Try again), and unchanged (nothing differs
 * since the last send; Send again sends `force`). A source already sent reads
 * "Send again", and its done reads "Updated in Foundry".
 *
 * **The live scene (#152, #154, D384).** While the campaign has a session in
 * progress and a GM's Foundry is connected (the server's `live_session`), an
 * actor send (not a journal) reads "Send to the live scene": the token goes,
 * hidden from the players, on the map the GM has open. "To Foundry’s actors
 * instead" does the ordinary send. Its done line names the map, or says Foundry
 * had no map open and the NPC went to the actors.
 *
 * The wording is in `SAYS`, in one place, because it is proposed (Wording
 * Review part "ad") and a change is a one-line swap.
 */

import { useEffect, useRef, useState } from "react";
import { Button, Icon } from "../ui/index.js";
import { fetchFoundry, fetchPushStatus, pushToFoundry } from "../api/foundry.js";
import "./SendToFoundry.css";

/** The journal's first done line (Wording Review part "ak"); a second send
 *  reads `SAYS.doneAgain`, "Updated in Foundry", as for an actor. */
export const JOURNAL_DONE = "Added to Foundry as a journal";

export const SAYS = {
  button: "Send to Foundry",
  sub: "To Foundry’s actors",
  subJournal: "To Foundry’s journals",
  again: "Send again",
  sending: "Sending…",
  done: "In Foundry",
  doneAgain: "Updated in Foundry",
  waiting: "Waiting for Foundry. It goes when a GM opens the world.",
  failed: (error) => `Foundry couldn’t add it: ${error}`,
  retry: "Try again",
  unchanged: "Already in Foundry, unchanged.",
  conjured: "A name and notes only: conjured NPCs have no stat block.",
  liveButton: "Send to the live scene",
  liveSub: (n) => `Session ${n} is being played`,
  instead: "To Foundry’s actors instead",
  noMap: (name) => `Foundry had no map open, so ${name} went to Foundry’s actors.`,
  noAttacks:
    "Sent without its attacks, actions and spells: this world’s compendium doesn’t have it.",
};

export const POLL_MS = 2000;
export const POLL_FOR_MS = 30000;

const OPEN = new Set(["queued", "sent"]);

/**
 * Whether Send to Foundry may be drawn for this campaign: `true`, `false`, or
 * `null` while the answer is on its way. A failed read (a player has no
 * Foundry status) is `false`: the button is absent. `enabled: false` asks
 * nothing, for a caller that passes `ready` down. `journal` asks whether a
 * journal may go instead: a journal is Foundry core, so it needs only a
 * paired world (`can_send_journal`), not an adapter or a matching system.
 */
export function useFoundryReady(campaignId, enabled = true, journal = false) {
  return useFoundryRead(campaignId, enabled, journal).ready;
}

/**
 * `useFoundryReady`'s answer and the live session's: `{ready, live}`. `live` is
 * the session number while a session is being played and a GM's Foundry is
 * connected (the server's `live_session`), else `null`. A caller with several
 * buttons reads this once and passes both down.
 */
export function useFoundryRead(campaignId, enabled = true, journal = false) {
  const [seen, setSeen] = useState({ id: null, ready: null, live: null });
  useEffect(() => {
    if (!enabled || !campaignId) return undefined;
    const ctrl = new AbortController();
    fetchFoundry(campaignId, { signal: ctrl.signal })
      .then((s) => {
        const number = s?.live_session?.number;
        setSeen({
          id: campaignId,
          ready: (journal ? s?.can_send_journal : s?.can_send) === true,
          live: Number.isInteger(number) ? number : null,
        });
      })
      .catch((err) => {
        if (err?.name !== "AbortError") setSeen({ id: campaignId, ready: false, live: null });
      });
    return () => ctrl.abort();
  }, [campaignId, enabled, journal]);
  return seen.id === campaignId ? { ready: seen.ready, live: seen.live } : { ready: null, live: null };
}

function Sender({ campaignId, sourceType, sourceId, sourceIndex, name, conjured, journal, live }) {
  // phase: loading | idle | sending | done | waiting | failed | unchanged
  const [s, setS] = useState({ phase: "loading", linked: false, kind: null, error: null, warning: null, placement: null, target: null, label: null });
  const alive = useRef(true);
  const timer = useRef(null);

  const source = { sourceType, sourceId, sourceIndex };
  const stop = () => {
    if (timer.current != null) clearTimeout(timer.current);
    timer.current = null;
  };

  /** Read `push-status` every 2 s until the command settles or 30 s are up. */
  const poll = (waited = 0) => {
    stop();
    timer.current = setTimeout(async () => {
      if (!alive.current) return;
      let read = null;
      try {
        read = await fetchPushStatus(campaignId, source);
      } catch {
        // A read that fails is tried again until the time is up.
      }
      if (!alive.current) return;
      const cmd = read?.command;
      if (cmd?.status === "done") {
        setS((p) => ({ ...p, phase: "done", linked: true, kind: cmd.kind, error: null, placement: cmd.placement ?? null, label: cmd.label ?? p.label }));
      } else if (cmd?.status === "failed") {
        setS((p) => ({ ...p, phase: "failed", kind: cmd.kind, error: cmd.error ?? "" }));
      } else if (waited + POLL_MS >= POLL_FOR_MS) {
        setS((p) => ({ ...p, phase: "waiting" }));
      } else {
        poll(waited + POLL_MS);
      }
    }, POLL_MS);
  };

  useEffect(() => {
    alive.current = true;
    const ctrl = new AbortController();
    fetchPushStatus(campaignId, source, { signal: ctrl.signal })
      .then((read) => {
        const cmd = read?.command;
        const base = {
          linked: Boolean(read?.linked),
          kind: cmd?.kind ?? null,
          error: null,
          warning: null,
          placement: cmd?.status === "done" ? (cmd.placement ?? null) : null,
          target: null,
          label: cmd?.label ?? null,
        };
        if (cmd && OPEN.has(cmd.status)) {
          setS({ ...base, phase: "sending" });
          poll();
        } else if (cmd?.status === "done") setS({ ...base, phase: "done" });
        else if (cmd?.status === "failed") setS({ ...base, phase: "failed", error: cmd.error ?? "" });
        else setS({ ...base, phase: "idle" });
      })
      .catch((err) => {
        if (err?.name !== "AbortError") setS((p) => ({ ...p, phase: "idle" }));
      });
    return () => {
      alive.current = false;
      ctrl.abort();
      stop();
    };
    // The source is fixed for this instance: the wrapper keys on it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const send = async ({ force = false, target = "directory" } = {}) => {
    stop();
    setS((p) => ({ ...p, phase: "sending", error: null, warning: null, placement: null, target }));
    try {
      const body = { source_type: sourceType, source_id: sourceId, source_index: sourceIndex };
      if (force) body.force = true;
      if (target === "active_scene") body.target = target;
      const res = await pushToFoundry(campaignId, body);
      if (!alive.current) return;
      const warning = res?.warning ? String(res.warning) : null;
      if (res?.delivery === "unchanged") {
        setS((p) => ({ ...p, phase: "unchanged", linked: true, warning }));
      } else if (res?.delivery === "waiting") {
        setS((p) => ({ ...p, phase: "waiting", kind: res.command?.kind ?? p.kind, warning }));
      } else {
        setS((p) => ({ ...p, phase: "sending", kind: res?.command?.kind ?? p.kind, warning }));
        poll();
      }
    } catch (err) {
      if (alive.current) setS((p) => ({ ...p, phase: "failed", error: err?.message ?? "" }));
    }
  };

  const { phase, linked } = s;
  if (phase === "loading") return null;

  const who = name ? ` ${name}` : "";
  const doneSays =
    s.kind === "update_actor" || s.kind === "update_journal"
      ? SAYS.doneAgain
      : s.kind === "create_journal"
        ? JOURNAL_DONE
        : SAYS.done;
  const showButton = phase === "idle" || phase === "sending" || phase === "done" || phase === "unchanged";
  // The live form (D384): only for an actor, and only while the table is playing.
  const inLive = live != null && !journal;
  const again = linked || phase === "unchanged";
  const label = inLive && phase === "idle" ? SAYS.liveButton : again ? SAYS.again : SAYS.button;
  const placement = s.placement;
  // The button sends where the last send went: a new token each time, or the
  // actors again after "instead". A first press in the live form is the scene.
  const lastTarget = s.target ?? (placement ? "active_scene" : null);
  const pressTarget = inLive ? (phase === "unchanged" ? "directory" : (lastTarget ?? "active_scene")) : "directory";
  // A retry repeats what failed, while the table is still live.
  const retryTarget = inLive && s.target === "active_scene" ? "active_scene" : "directory";

  return (
    <div className="sendf">
      {showButton && (
        <Button
          size="sm"
          busy={phase === "sending"}
          aria-label={
            // WCAG 2.5.3: the accessible name starts with the visible label,
            // then says which one, for screens with several (render check).
            phase === "sending" ? undefined : who ? `${label}:${who}` : undefined
          }
          onClick={() => send({ force: phase === "unchanged", target: pressTarget })}
        >
          {inLive && phase !== "sending" && (
            <>
              <Icon name="reveal" />{" "}
            </>
          )}
          {phase === "sending" ? SAYS.sending : label}
        </Button>
      )}
      {showButton && inLive && <span className="sendf__sub">{SAYS.liveSub(live)}</span>}
      {!inLive && !linked && phase === "idle" && <span className="sendf__sub">{journal ? SAYS.subJournal : SAYS.sub}</span>}
      {inLive && phase === "idle" && (
        <button type="button" className="linkish sendf__instead" onClick={() => send({ target: "directory" })}>
          {SAYS.instead}
        </button>
      )}
      <div className="sendf__state" role="status">
        {phase === "done" && placement?.placed === true && (
          <span>
            <Icon name="good" /> On <b>{placement.scene_name}</b>, hidden from the players
          </span>
        )}
        {phase === "done" && placement?.placed === false && (
          <span>
            <Icon name="warning" /> {SAYS.noMap(name || s.label)}
          </span>
        )}
        {phase === "done" && !placement && (
          <span>
            <Icon name="good" /> {doneSays}
          </span>
        )}
        {phase === "waiting" && (
          <span>
            <Icon name="warning" /> {SAYS.waiting}
          </span>
        )}
        {phase === "unchanged" && <span>{SAYS.unchanged}</span>}
      </div>
      {phase === "failed" && (
        <p className="sendf__fail" role="alert">
          <Icon name="warning" /> {SAYS.failed(s.error)}{" "}
          <button
            type="button"
            className="linkish sendf__retry"
            aria-label={who ? `${SAYS.retry}:${who}` : undefined}
            onClick={() => send({ target: retryTarget })}
          >
            {SAYS.retry}
          </button>
        </p>
      )}
      {s.warning && (
        <p className="sendf__warn">
          <Icon name="warning" /> {s.warning === "true" ? SAYS.noAttacks : s.warning}
        </p>
      )}
      {conjured && <p className="sendf__note">{SAYS.conjured}</p>}
    </div>
  );
}

/**
 * @param {object} props
 * @param {string} props.campaignId
 * @param {"generation_result"|"lore_entry"|"reference_entry"} props.sourceType
 * @param {string} props.sourceId
 * @param {number} [props.sourceIndex]
 * @param {string} [props.name] the thing's name, for the button's accessible name
 * @param {boolean} [props.journal] the thing is a wiki page that goes as a journal, not an actor
 * @param {boolean} [props.conjured] adds the "name and notes only" line
 * @param {boolean|null} [props.ready] the answer of `useFoundryReady`, when the caller asked once for several buttons
 * @param {number|null} [props.live] the live session's number from `useFoundryRead`, passed with `ready`
 */
export default function SendToFoundry({ campaignId, sourceType, sourceId, sourceIndex = 0, name, conjured = false, journal = false, ready, live: liveIn = null }) {
  const own = useFoundryRead(campaignId, ready === undefined, journal);
  const can = ready === undefined ? own.ready : ready;
  const live = ready === undefined ? own.live : liveIn;
  if (!can || !sourceId) return null;
  return (
    <Sender
      key={`${sourceType}:${sourceId}:${sourceIndex}`}
      campaignId={campaignId}
      sourceType={sourceType}
      sourceId={sourceId}
      sourceIndex={sourceIndex}
      name={name}
      conjured={conjured}
      journal={journal}
      live={live}
    />
  );
}
