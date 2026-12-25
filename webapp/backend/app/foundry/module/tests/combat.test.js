import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { combatData, combatFrame, createCombat, DEBOUNCE_MS, MAX_COMBATANTS } from "../scripts/combat.js";

// A Combat in Foundry 14's shape: round, turn (an index into turns), turns (the
// sorted Combatants) and combatants.
const cb = (id, name, initiative, extra = {}) => ({ id, name, initiative, hidden: false, isDefeated: false, ...extra });
function combat(overrides = {}) {
  const turns = [cb("c1", "Ossian Vale", 18), cb("c2", "Goblin Boss", 14, { hidden: true }), cb("c3", "Wren Halloway", 9)];
  return { id: "cmb1", round: 3, turn: 0, turns, combatants: turns, ...overrides };
}

test("combatData reads round, turn and the combatants in turn order", () => {
  const d = combatData(combat());
  assert.equal(d.combat_id, "cmb1");
  assert.equal(d.round, 3);
  assert.equal(d.turn, 0);
  assert.deepEqual(d.combatants.map((c) => c.name), ["Ossian Vale", "Goblin Boss", "Wren Halloway"]);
  assert.deepEqual(d.combatants[1], { id: "c2", name: "Goblin Boss", initiative: 14, hidden: true, name_hidden: false, defeated: false });
});

test("combatData says whose name the players can't see on the token", () => {
  const unreadable = { get playersCanSeeName() { throw new Error("no"); } };
  const d = combatData(combat({ turns: [
    cb("c1", "A", 4, { token: { playersCanSeeName: true } }),
    cb("c2", "B", 3, { token: { playersCanSeeName: false } }),
    cb("c3", "C", 2, { token: unreadable }),
    cb("c4", "D", 1, { token: null }),
  ] }));
  assert.deepEqual(d.combatants.map((c) => c.name_hidden), [false, true, true, false]);
  assert.equal(d.combatants[1].name, "B");
});

test("combatData reads defeated, an empty initiative, and a turn before the first", () => {
  const d = combatData(combat({ round: 0, turn: null, turns: [cb("c1", "A", null, { isDefeated: true })] }));
  assert.equal(d.round, 1);
  assert.equal(d.turn, null);
  assert.equal(d.combatants[0].initiative, null);
  assert.equal(d.combatants[0].defeated, true);
});

test("combatData falls back to combatants when turns is empty, and drops bad ids", () => {
  const d = combatData(combat({ turns: [], combatants: [cb("ok1", "A", 1), cb("bad id!", "B", 2), null] }));
  assert.deepEqual(d.combatants.map((c) => c.id), ["ok1"]);
});

test("combatData strips markup from a name and caps the list", () => {
  const many = Array.from({ length: MAX_COMBATANTS + 20 }, (_, i) => cb(`x${i}`, i === 0 ? "<b>Bold</b>  one" : "n", i));
  const d = combatData(combat({ turns: many }));
  assert.equal(d.combatants.length, MAX_COMBATANTS);
  assert.equal(d.combatants[0].name, "Bold one");
});

test("combatData is null for no combat or an id Wayside Table cannot keep", () => {
  assert.equal(combatData(null), null);
  assert.equal(combatData({ id: "no spaces", turns: [] }), null);
});

test("combatFrame is an event named combat; nothing, or nobody, ends the fight", () => {
  const f = combatFrame(combat());
  assert.equal(f.type, "event");
  assert.equal(f.name, "combat");
  assert.equal(f.data.combatants.length, 3);
  for (const empty of [null, combat({ turns: [], combatants: [] })]) {
    const e = combatFrame(empty);
    assert.equal(e.data.combat_id, null);
    assert.deepEqual(e.data.combatants, []);
  }
});

function harness({ holder = true, active = combat() } = {}) {
  const h = { sent: [], timers: [], holder, active };
  h.deps = {
    active: () => h.active,
    send: (f) => h.sent.push(f),
    isHolder: () => h.holder,
    setTimeout: (fn, ms) => { h.timers.push({ fn, ms, live: true }); return h.timers.length - 1; },
    clearTimeout: (i) => { if (h.timers[i]) h.timers[i].live = false; },
    log: { debug: () => {} },
  };
  h.combat = createCombat(h.deps);
  h.fire = () => h.timers.filter((t) => t.live).forEach((t) => { t.live = false; t.fn(); });
  return h;
}

test("a burst of hooks sends one report, after the debounce", () => {
  const h = harness();
  h.combat.changed();
  h.combat.changed();
  h.combat.changed();
  assert.equal(h.sent.length, 0);
  assert.equal(h.timers.filter((t) => t.live).length, 1);
  assert.equal(h.timers[0].ms, DEBOUNCE_MS);
  h.fire();
  assert.equal(h.sent.length, 1);
  assert.equal(h.sent[0].data.round, 3);
});

test("only the holder sends", () => {
  const h = harness({ holder: false });
  h.combat.changed();
  assert.equal(h.timers.length, 0);
  assert.equal(h.combat.report(), false);
  assert.equal(h.sent.length, 0);
});

test("a combat that ended is reported as none", () => {
  const h = harness();
  h.combat.changed();
  h.active = null;
  h.fire();
  assert.equal(h.sent[0].data.combat_id, null);
});

test("reset drops a pending report", () => {
  const h = harness();
  h.combat.changed();
  h.combat.reset();
  h.fire();
  assert.equal(h.sent.length, 0);
});

test("a throwing active() reports no combat rather than failing", () => {
  const h = harness();
  h.deps.active = () => { throw new Error("no"); };
  h.combat = createCombat(h.deps);
  assert.equal(h.combat.report(), true);
  assert.equal(h.sent[0].data.combat_id, null);
});

test("the module never starts, advances or ends a combat", () => {
  const src = readFileSync(new URL("../scripts/combat.js", import.meta.url), "utf8");
  assert.doesNotMatch(src, /nextTurn|nextRound|startCombat|endCombat|rollInitiative|\.delete\(|\.update\(/);
});
