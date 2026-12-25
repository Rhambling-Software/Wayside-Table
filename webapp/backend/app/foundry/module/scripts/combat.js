// The active combat, sent to Wayside Table as the turn order (#1553, D398).
// Contract: docs/design/turns-and-lines.md, "Foundry". No Foundry globals in
// here: the world is reached through injected functions, so the tests drive
// every path with fakes.
//
// READ ONLY. Nothing here starts, advances or ends a combat: Wayside Table shows
// what this reports. Only the holder's browser sends. A burst of hooks (a
// whole initiative roll is one update per combatant) sends once.
//
// Wayside Table leaves a combatant Foundry marks `hidden` off the players' view
// (D399), and shows the players "A creature" for one whose token keeps its name
// from them (`name_hidden`, D366). Both names still travel, because the GM's own
// view lists them.

export const MAX_COMBATANTS = 100;
export const NAME_MAX = 100;
export const ID_MAX = 64;
export const DEBOUNCE_MS = 400;
const ID_RE = /^[A-Za-z0-9]{1,64}$/;

const cleanName = (v) =>
  (typeof v === "string" ? v.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim() : "").slice(0, NAME_MAX);

/** Whether the players can't see a combatant's name on its token; one that
 *  can't be read counts as hidden, and a combatant with no token has no name
 *  kept from them. CHECK: combatant.token is the TokenDocument and
 *  TokenDocument#playersCanSeeName a getter over its displayName mode. */
function nameHidden(c) {
  try { return c.token?.playersCanSeeName === false; } catch { return true; }
}

function initiativeOf(value) {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/**
 * One Combat document as the report's `data`, or null when there is nothing to
 * report (no combat, or no id Wayside Table can keep). The combatants are in turn
 * order. CHECK: combat.turns is the sorted array of Combatants in Foundry 14
 * (combat.combatants, an EmbeddedCollection, is the unsorted fallback);
 * combat.round and combat.turn (an index into turns, null before the first);
 * combatant.name, .initiative, .hidden and .isDefeated.
 */
export function combatData(combat) {
  if (!combat || typeof combat.id !== "string" || !ID_RE.test(combat.id)) return null;
  const source = Array.isArray(combat.turns) && combat.turns.length > 0
    ? combat.turns
    : Array.from(combat.combatants ?? []);
  const combatants = [];
  for (const c of source) {
    if (combatants.length >= MAX_COMBATANTS) break;
    if (!c || typeof c.id !== "string" || !ID_RE.test(c.id)) continue;
    combatants.push({
      id: c.id,
      name: cleanName(c.name) || "Unnamed",
      initiative: initiativeOf(c.initiative),
      hidden: c.hidden === true,
      name_hidden: nameHidden(c),
      defeated: c.isDefeated === true || c.defeated === true,
    });
  }
  const round = Number.isInteger(combat.round) && combat.round > 0 ? combat.round : 1;
  const turn = Number.isInteger(combat.turn) && combat.turn >= 0 ? combat.turn : null;
  return { combat_id: combat.id, round, turn, combatants };
}

/** The `combat` event frame. No combat, or one with nobody in it, ends the fight. */
export function combatFrame(combat) {
  const data = combatData(combat);
  if (!data || data.combatants.length === 0) {
    return { type: "event", name: "combat", data: { combat_id: null, round: 1, turn: null, combatants: [] } };
  }
  return { type: "event", name: "combat", data };
}

/**
 * deps:
 *   active()      the combat of the viewed scene, or null (CHECK: game.combats.active)
 *   send(frame)   the link's send
 *   isHolder()    whether this browser holds the link
 *   setTimeout / clearTimeout
 *   log           { debug }: never given a name
 */
export function createCombat(deps) {
  const { active, send, isHolder, setTimeout, clearTimeout, log } = deps;
  let timer = null;

  function current() {
    try { return active() ?? null; } catch { return null; }
  }

  /** Send the combat as it is now. */
  function report() {
    if (!isHolder()) return false;
    send(combatFrame(current()));
    log.debug("quest-board | combat reported");
    return true;
  }

  return {
    report,
    /** Any combat or combatant hook: send once for a burst. */
    changed() {
      if (!isHolder()) return;
      if (timer !== null) clearTimeout(timer);
      timer = setTimeout(() => {
        timer = null;
        report();
      }, DEBOUNCE_MS);
    },
    /** The link is gone or this browser is not the holder: drop a pending send. */
    reset() {
      if (timer !== null) clearTimeout(timer);
      timer = null;
    },
  };
}
