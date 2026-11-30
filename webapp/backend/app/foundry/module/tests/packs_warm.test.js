// Warming the compendium indexes in the background (rc2 live check: the first
// lookup in a Foundry session waited about 54 s for dnd5e's equipment24 index).
import { test } from "node:test";
import assert from "node:assert/strict";
import { findInPack, packIndex, lookupPackIds, warmPacks } from "../scripts/packs.js";
import { LOOKUP_PACKS, SUBCLASS_PACK } from "../scripts/sheets.js";
import { LOOKUP_PACKS_5E } from "../scripts/sheets5e.js";

const noPause = async () => {};

function pack(entries) {
  const calls = [];
  return {
    calls,
    getIndex: async (opts) => { calls.push(["getIndex", opts]); return entries; },
    getDocument: async () => null,
  };
}

test("each pack's index is loaded once per session, however many ask", async () => {
  const p = pack([{ _id: "a", name: "Longbow", type: "weapon" }]);
  const packs = { "dnd5e.equipment24": p };
  assert.equal(await warmPacks(["dnd5e.equipment24", "dnd5e.equipment24"], (id) => packs[id], { pause: noPause }), 2);
  assert.equal(await findInPack(p, "longbow"), "a");
  assert.equal(await findInPack(p, "Longbow", { type: "weapon" }), "a");
  assert.equal(p.calls.filter(([k]) => k === "getIndex").length, 1);
});

test("a send that arrives while a pack is warming shares the same load", async () => {
  let release;
  const gate = new Promise((r) => { release = r; });
  let loads = 0;
  const slow = {
    getIndex: async () => { loads += 1; await gate; return [{ _id: "s1", name: "Shortsword", type: "weapon" }]; },
    getDocument: async () => null,
  };
  const warming = warmPacks(["p"], () => slow, { pause: noPause });
  const lookup = findInPack(slow, "Shortsword");
  release();
  assert.equal(await lookup, "s1");
  await warming;
  assert.equal(loads, 1);
});

test("a pack that fails to warm is harmless and is tried again by the lookup", async () => {
  let tries = 0;
  const flaky = {
    getIndex: async () => {
      tries += 1;
      if (tries === 1) throw new Error("down");
      return [{ _id: "r1", name: "Rope", type: "loot" }];
    },
    getDocument: async () => null,
  };
  const ok = pack([{ _id: "o1", name: "Torch", type: "loot" }]);
  const packs = { flaky, ok, absent: null };
  assert.equal(await warmPacks(["flaky", "absent", "ok"], (id) => packs[id], { pause: noPause }), 1);
  assert.equal(await findInPack(flaky, "rope"), "r1");
  assert.equal(tries, 2);
  assert.equal((await packIndex(ok)).length, 1);
});

test("warming never throws, even when looking a pack up does", async () => {
  assert.equal(await warmPacks(["x"], () => { throw new Error("no packs"); }, { pause: noPause }), 0);
  assert.equal(await warmPacks(undefined, () => null, { pause: noPause }), 0);
});

test("the packs warmed are each system's lookup packs, once, 2024 first for 5e", () => {
  const maps = { pf2e: LOOKUP_PACKS, pf2eSubclass: SUBCLASS_PACK, dnd5e: LOOKUP_PACKS_5E };
  const pf = lookupPackIds("pf2e", maps);
  assert.ok(pf.includes("pf2e.equipment-srd") && pf.includes(SUBCLASS_PACK));
  assert.equal(new Set(pf).size, pf.length);
  const dd = lookupPackIds("dnd5e", maps);
  assert.ok(dd.includes("dnd5e.equipment24") && dd.includes("dnd5e.items"));
  assert.ok(dd.indexOf("dnd5e.equipment24") < dd.indexOf("dnd5e.items"));
  assert.equal(new Set(dd).size, dd.length);
  assert.deepEqual(lookupPackIds("swade", maps), []);
});
