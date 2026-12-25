import { test } from "node:test";
import assert from "node:assert/strict";
import { APPLIED_MAX, applyCoins, checkLedger, COIN_RATES, createLedger } from "../scripts/ledger.js";
import { createCharacterApplier } from "../scripts/sheets.js";
import { createApplier } from "../scripts/apply.js";

const getProperty = (doc, path) => path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), doc);
const setDeep = (o, path, v) => { const k = path.split("."); let n = o; k.slice(0, -1).forEach((x) => { n = n[x] ??= {}; }); n[k.at(-1)] = v; };
const E1 = "11111111-1111-1111-1111-111111111111";
const E2 = "22222222-2222-2222-2222-222222222222";
let seq = 0;

function world({ packs = {}, compendium = {}, purse = null } = {}) {
  const actors = [];
  const log = [];
  const makeActor = (data) => {
    const a = { id: `A${++seq}`, type: data.type ?? "character", name: data.name ?? "Wren", flags: data.flags ?? {}, system: data.system ?? {}, items: data.items ?? [] };
    a.update = async (patch) => { log.push(["update", patch]); for (const [k, v] of Object.entries(patch)) setDeep(a, k, v); };
    actors.push(a);
    return a;
  };
  const deps = {
    actors: () => actors,
    getActor: (id) => actors.find((a) => a.id === id) ?? null,
    updateActor: (a, patch) => a.update(patch),
    fromCompendium: async (pack, id) => structuredClone(compendium[`${pack}.${id}`] ?? null),
    actorItems: (a) => a.items,
    createItems: async (a, list) => list.map((d) => { const it = { id: `I${++seq}`, ...structuredClone(d) }; a.items.push(it); log.push(["create", d.name]); return it; }),
    updateItem: async (it, patch) => { log.push(["updateItem", it.name, patch]); for (const [k, v] of Object.entries(patch)) setDeep(it, k, v); },
    deleteItems: async (a, ids) => { log.push(["delete", ids]); a.items = a.items.filter((i) => !ids.includes(i.id)); },
    getProperty,
    findInPack: async (pack, name) => (packs[pack] ?? {})[name.toLowerCase()] ?? null,
    addCoins: async (a, coins) => { log.push(["addCoins", coins]); for (const [k, v] of Object.entries(coins)) purse[k] = (purse[k] ?? 0) + v; },
    removeCoins: async (a, coins) => {
      log.push(["removeCoins", coins]);
      const rates = COIN_RATES.pf2e;
      const have = Object.entries(purse).reduce((t, [k, v]) => t + v * rates[k], 0);
      const want = Object.entries(coins).reduce((t, [k, v]) => t + v * rates[k], 0);
      if (want > have) return false;
      for (const [k, v] of Object.entries(coins)) purse[k] = (purse[k] ?? 0) - v;
      return true;
    },
  };
  const characters = createCharacterApplier(deps);
  const applier = createApplier({ characters, actors: () => actors, getActor: deps.getActor, createActor: async () => { throw new Error("npc"); }, updateActor: deps.updateActor, fromCompendium: async () => null, log: { debug() {} } });
  return { actors, log, applier, makeActor, deps };
}

const frame = (payload, id = "c1") => ({ id, kind: "set_play", payload });
const loot = (entries, extra = {}) => ({ entries, packs: ["dnd5e.items"], fallback_type: "loot", ...extra });

test("applyCoins adds and takes away, making change from larger coins first", () => {
  const r = COIN_RATES.dnd5e;
  assert.deepEqual(applyCoins({ gp: 10 }, { gp: 5 }, r), { pp: 0, gp: 15, ep: 0, sp: 0, cp: 0 });
  // 5 sp from a purse of gold: one gold piece is broken.
  assert.deepEqual(applyCoins({ gp: 2 }, { sp: -5 }, r), { pp: 0, gp: 1, ep: 0, sp: 5, cp: 0 });
  // Not enough: null, nothing changes.
  assert.equal(applyCoins({ gp: 1 }, { gp: -2 }, r), null);
  // Only silver to pay a gold piece with: the purse is counted out again.
  assert.deepEqual(applyCoins({ sp: 25 }, { gp: -1 }, r), { pp: 0, gp: 1, ep: 0, sp: 5, cp: 0 });
});

test("checkLedger refuses what isn't a coin, a system it doesn't know, and malformed items", () => {
  assert.throws(() => checkLedger({ system: "pf2e", coins: { ep: 1 } }), /malformed/);
  assert.throws(() => checkLedger({ system: "swade", coins: { gp: 1 } }), /doesn't support/);
  assert.throws(() => checkLedger({ system: "dnd5e", loot: loot([{ entry: "nope", name: "Rope", qty: 1 }]) }), /malformed/);
  assert.throws(() => checkLedger({ system: "dnd5e", loot: loot([], { packs: ["../x"] }) }), /malformed/);
  assert.throws(() => checkLedger({ system: "dnd5e", loot: loot([], { fallback_type: "spell" }) }), /malformed/);
  const ok = checkLedger({ system: "dnd5e", coins: { gp: 5, sp: 0 } });
  assert.deepEqual(ok.coins, { gp: 5 });
});

test("a dnd5e ledger change moves the coins by the difference, never sets a total (#1464)", async () => {
  const w = world();
  const a = w.makeActor({ system: { currency: { pp: 1, gp: 3, ep: 0, sp: 0, cp: 7 } } });
  const out = await w.applier.apply(frame({ document_id: a.id, values: [], ledger: { system: "dnd5e", coins: { gp: -5 } } }));
  assert.equal(out.ok, true, out.error);
  assert.deepEqual(a.system.currency, { pp: 0, gp: 8, ep: 0, sp: 0, cp: 7 });
  assert.deepEqual(out.result.coins, { gp: -5 });
  const poor = await w.applier.apply(frame({ document_id: a.id, values: [], ledger: { system: "dnd5e", coins: { pp: -9 } } }, "c2"));
  assert.equal(poor.ok, false);
  assert.equal(poor.frame.error_code, "invalid");
  assert.equal(a.system.currency.gp, 8, "a purse that can't pay is left as it was");
});

test("pf2e coins go through pf2e's own purse, taken before given", async () => {
  const purse = { gp: 2 };
  const w = world({ purse });
  const a = w.makeActor({ system: {} });
  const out = await w.applier.apply(frame({ document_id: a.id, values: [], ledger: { system: "pf2e", coins: { gp: -1, sp: 5 } } }));
  assert.equal(out.ok, true, out.error);
  assert.deepEqual(w.log.filter((l) => l[0].endsWith("Coins")).map((l) => l[0]), ["removeCoins", "addCoins"]);
  assert.deepEqual(purse, { gp: 1, sp: 5 });
  const poor = await w.applier.apply(frame({ document_id: a.id, values: [], ledger: { system: "pf2e", coins: { gp: -50, sp: 5 } } }, "c2"));
  assert.equal(poor.ok, false);
  assert.deepEqual(purse, { gp: 1, sp: 5 }, "nothing given when the taking failed");
});

test("ledger items: made with the ledger flag, from the compendium or as plain loot", async () => {
  const w = world({ packs: { "dnd5e.items": { rope: "R1" } }, compendium: { "dnd5e.items.R1": { _id: "R1", name: "Rope", type: "loot", system: { weight: 5 }, flags: { "quest-board": { row: "r9" } } } } });
  const a = w.makeActor({});
  const out = await w.applier.apply(frame({ document_id: a.id, values: [], ledger: { system: "dnd5e", loot: loot([
    { entry: E1, name: "Rope", qty: 2 },
    { entry: E2, name: "Glittering Idol", qty: 1 },
  ]) } }));
  assert.equal(out.ok, true, out.error);
  const rope = a.items.find((i) => i.name === "Rope");
  assert.equal(rope.system.quantity, 2);
  assert.equal(rope.system.weight, 5);
  assert.deepEqual(rope.flags["quest-board"], { loot: E1 }, "only the ledger flag, never a build row");
  assert.equal(a.items.find((i) => i.name === "Glittering Idol").type, "loot");
  assert.deepEqual(Object.keys(out.result.loot.items).sort(), [E1, E2]);
});

test("only Wayside Table's ledger items are removed; Foundry's own are never touched", async () => {
  const w = world();
  const a = w.makeActor({ items: [
    { id: "I1", name: "Rope", type: "loot", flags: { "quest-board": { loot: E1 } }, system: { quantity: 1 } },
    { id: "I2", name: "Their Sword", type: "weapon", flags: {}, system: { quantity: 1 } },
    { id: "I3", name: "Sheet Shield", type: "equipment", flags: { "quest-board": { row: "r1" } }, system: { quantity: 1 } },
  ] });
  const out = await w.applier.apply(frame({ document_id: a.id, values: [], ledger: { system: "dnd5e", loot: loot([]) } }));
  assert.equal(out.ok, true, out.error);
  assert.deepEqual(a.items.map((i) => i.id), ["I2", "I3"]);
});

test("Foundry's own item added to the ledger gets the flag, not a twin; a quantity change is a difference", async () => {
  const w = world();
  const a = w.makeActor({ items: [
    { id: "I7", name: "Potion of Healing", type: "consumable", flags: {}, system: { quantity: 3 } },
    { id: "I8", name: "Rope", type: "loot", flags: { "quest-board": { loot: E2 } }, system: { quantity: 4 } },
  ] });
  const out = await w.applier.apply(frame({ document_id: a.id, values: [], ledger: { system: "dnd5e", loot: loot([
    { entry: E1, name: "Potion of Healing", qty: 3, item_id: "I7" },
    { entry: E2, name: "Rope", qty: 6, qty_delta: 1 },
  ]) } }));
  assert.equal(out.ok, true, out.error);
  assert.equal(a.items.length, 2, "nothing made");
  assert.equal(a.items[0].flags["quest-board"].loot, E1);
  assert.equal(a.items[0].system.quantity, 3, "Foundry's quantity is kept");
  assert.equal(a.items[1].system.quantity, 5, "4 in Foundry, plus the one the ledger added");
  assert.deepEqual(out.result.loot.items, { [E1]: "I7", [E2]: "I8" });
});

test("a ledger change needs no values, and still refuses a non-character", async () => {
  const w = world();
  const npc = w.makeActor({ type: "npc" });
  const out = await w.applier.apply(frame({ document_id: npc.id, values: [], ledger: { system: "dnd5e", coins: { gp: 1 } } }));
  assert.equal(out.frame.error_code, "not_allowed");
});

test("an item that fails after the coins moved is reported, not thrown", async () => {
  const w = world();
  const a = w.makeActor({ system: { currency: { gp: 10 } } });
  w.deps.createItems = async () => { throw new Error("boom"); };
  const ledger = createLedger(w.deps);
  const out = await ledger.apply(a, checkLedger({ system: "dnd5e", coins: { gp: 1 }, loot: loot([{ entry: E1, name: "Rope", qty: 1 }]) }));
  assert.equal(a.system.currency.gp, 11);
  assert.equal(out.loot.error, true);
});

// ── A command that arrives twice (#1769) ─────────────────────────────────────

/** The same world after the browser was reloaded: nothing remembered but it. */
function reloaded(w) {
  return createApplier({ characters: createCharacterApplier(w.deps), actors: () => w.actors, getActor: w.deps.getActor, createActor: async () => { throw new Error("npc"); }, updateActor: w.deps.updateActor, fromCompendium: async () => null, log: { debug() {} } });
}
const actorsPatches = (w) => w.log.filter((l) => l[0] === "update").map((l) => l[1]);

test("coins move once for a command, however often it arrives", async () => {
  const w = world();
  const a = w.makeActor({ system: { currency: { gp: 10 } } });
  const f = frame({ document_id: a.id, values: [], ledger: { system: "dnd5e", coins: { gp: 50 } } });
  await w.applier.apply(f);
  const again = await reloaded(w).apply(f);
  assert.equal(again.ok, true);
  assert.deepEqual(again.result.coins, { gp: 50 }, "the answer still says what the command did");
  assert.equal(a.system.currency.gp, 60);
  assert.equal(actorsPatches(w).length, 1);
  assert.equal(actorsPatches(w)[0]["system.currency.gp"], 60);
  assert.deepEqual(actorsPatches(w)[0]["flags.quest-board.ledger"], ["c1"], "in the same write as the coins");
  await reloaded(w).apply({ ...f, id: "c2" });
  assert.equal(a.system.currency.gp, 110, "another command is another change");
});

test("pf2e coins move once too, and a note that can't be kept isn't told as a failure", async () => {
  const purse = { gp: 2 };
  const w = world({ purse });
  const a = w.makeActor({ system: {} });
  const f = frame({ document_id: a.id, values: [], ledger: { system: "pf2e", coins: { gp: 3 } } });
  await w.applier.apply(f);
  await reloaded(w).apply(f);
  assert.equal(purse.gp, 5);
  w.deps.updateActor = async () => { throw new Error("no"); };
  const out = await reloaded(w).apply({ ...f, id: "c2" });
  assert.equal(out.ok, true, out.error);
  assert.equal(purse.gp, 8);
});

test("a purse that can't pay isn't remembered as paid", async () => {
  const w = world();
  const a = w.makeActor({ system: { currency: { gp: 1 } } });
  const f = frame({ document_id: a.id, values: [], ledger: { system: "dnd5e", coins: { gp: -5 } } });
  assert.equal((await w.applier.apply(f)).ok, false);
  a.system.currency.gp = 9;
  assert.equal((await reloaded(w).apply(f)).ok, true);
  assert.equal(a.system.currency.gp, 4);
});

test("an actor remembers its last commands, not all of them", async () => {
  const w = world();
  const a = w.makeActor({ system: { currency: { gp: 0 } } });
  for (let i = 0; i < APPLIED_MAX + 5; i += 1) await w.applier.apply(frame({ document_id: a.id, values: [], ledger: { system: "dnd5e", coins: { gp: 1 } } }, `c${i}`));
  assert.equal(a.flags["quest-board"].ledger.length, APPLIED_MAX);
  assert.equal(a.flags["quest-board"].ledger.at(-1), `c${APPLIED_MAX + 4}`);
});

test("pf2e coins that can't be given put back what was taken", async () => {
  const purse = { gp: 2 };
  const w = world({ purse });
  const a = w.makeActor({ system: {} });
  const give = w.deps.addCoins;
  let calls = 0;
  w.deps.addCoins = async (...args) => { calls += 1; if (calls === 1) throw new Error("offline"); return give(...args); };
  const out = await reloaded(w).apply(frame({ document_id: a.id, values: [], ledger: { system: "pf2e", coins: { gp: -1, sp: 5 } } }));
  assert.equal(out.ok, false);
  assert.deepEqual(purse, { gp: 2 });
  assert.equal(a.flags["quest-board"]?.ledger, undefined);
});

test("a quantity change is made once for a command", async () => {
  const w = world();
  const a = w.makeActor({ items: [{ id: "I-pot", type: "loot", name: "Potion", system: { quantity: 2 }, flags: { "quest-board": { loot: E1 } } }] });
  const f = frame({ document_id: a.id, values: [], ledger: { system: "dnd5e", loot: loot([{ entry: E1, name: "Potion", qty: 5, qty_delta: 3 }]) } });
  await w.applier.apply(f);
  const again = await reloaded(w).apply(f);
  assert.deepEqual(again.result.loot, { items: { [E1]: "I-pot" }, created: 0, removed: 0 });
  assert.equal(a.items[0].system.quantity, 5);
  await reloaded(w).apply({ ...f, id: "c2" });
  assert.equal(a.items[0].system.quantity, 8);
});

test("when one item fails, the answer names the ones that are there", async () => {
  const w = world();
  const a = w.makeActor({ items: [
    { id: "I-pot", type: "loot", name: "Potion", system: { quantity: 2 }, flags: { "quest-board": { loot: E1 } } },
    { id: "I-old", type: "loot", name: "Old", system: { quantity: 1 }, flags: { "quest-board": { loot: "33333333-3333-3333-3333-333333333333" } } },
  ] });
  w.deps.createItems = async () => { throw new Error("validation"); };
  const out = await reloaded(w).apply(frame({ document_id: a.id, values: [], ledger: { system: "dnd5e", loot: loot([{ entry: E1, name: "Potion", qty: 5, qty_delta: 3 }, { entry: E2, name: "Rope", qty: 1 }]) } }));
  assert.deepEqual(out.result.loot, { items: { [E1]: "I-pot" }, created: 0, removed: 1, error: true });
  // And one whose own write fails isn't named.
  w.deps.updateItem = async () => { throw new Error("no"); };
  const next = await reloaded(w).apply(frame({ document_id: a.id, values: [], ledger: { system: "dnd5e", loot: loot([{ entry: E1, name: "Potion", qty: 6, qty_delta: 1 }]) } }, "c2"));
  assert.deepEqual(next.result.loot, { items: {}, created: 0, removed: 0, error: true });
  // Items Foundry refused without an error are missing too.
  w.deps.createItems = async () => [];
  const none = await reloaded(w).apply(frame({ document_id: a.id, values: [], ledger: { system: "dnd5e", loot: loot([{ entry: E1, name: "Potion", qty: 5 }, { entry: E2, name: "Rope", qty: 1 }]) } }, "c3"));
  assert.deepEqual(none.result.loot, { items: { [E1]: "I-pot" }, created: 0, removed: 0, error: true });
});
