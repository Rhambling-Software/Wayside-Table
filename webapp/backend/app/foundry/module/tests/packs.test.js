import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { findInPack } from "../scripts/packs.js";

// A pack whose default index carries `type`, as Foundry 13+ indexes do.
function pack(entries, docs = {}) {
  const calls = [];
  return {
    calls,
    getIndex: async (opts) => { calls.push(["getIndex", opts]); return entries; },
    getDocument: async (id) => { calls.push(["getDocument", id]); return docs[id] ?? null; },
  };
}

test("a typed lookup reads the default index and never asks for fields", async () => {
  const p = pack([
    { _id: "f1", name: "Soldier", type: "feat" },
    { _id: "b1", name: "Soldier", type: "background" },
  ]);
  assert.equal(await findInPack(p, "soldier", { type: "background" }), "b1");
  assert.deepEqual(p.calls, [["getIndex", undefined]]);
});

test("an index entry with no type is checked by fetching that one document", async () => {
  const p = pack([{ _id: "x1", name: "Rope" }, { _id: "x2", name: "Rope" }], { x1: { type: "loot" }, x2: { type: "consumable" } });
  assert.equal(await findInPack(p, "Rope", { type: "consumable" }), "x2");
  assert.ok(p.calls.every(([kind, arg]) => kind !== "getIndex" || arg === undefined));
});

test("a prefix lookup prefers the exact name, and an absent pack finds nothing", async () => {
  const p = pack([{ _id: "r1", name: "Thief Racket", type: "feat" }, { _id: "r0", name: "Thief", type: "feat" }]);
  assert.equal(await findInPack(p, "Thief", { prefix: true }), "r0");
  assert.equal(await findInPack(p, "Thief Racket"), "r1");
  assert.equal(await findInPack(null, "Thief"), null);
});

test("no module script asks a pack for an index with fields", () => {
  const dir = new URL("../scripts/", import.meta.url);
  for (const name of readdirSync(dir).filter((n) => n.endsWith(".js"))) {
    const src = readFileSync(new URL(name, dir), "utf8");
    assert.ok(!/getIndex\(\s*\{/.test(src), `${name} passes options to getIndex`);
  }
});
