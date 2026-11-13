import { test } from "node:test";
import assert from "node:assert/strict";
import { createApplier, planHpUpdate } from "../scripts/apply.js";

const sys = (hp) => ({ attributes: { hp }, other: 1 });

test("full HP stays full at the new max", () => {
  const r = planHpUpdate(sys({ value: 45, max: 45 }), { value: 40, max: 40 });
  assert.deepEqual(r.system.attributes.hp, { max: 45 });
  assert.equal(r.hpValue, 45);
});

test("damaged keeps its damage", () => {
  const r = planHpUpdate(sys({ value: 45, max: 45 }), { value: 30, max: 40 });
  assert.deepEqual(r.system.attributes.hp, { max: 45 });
  assert.equal(r.hpValue, null); // the value is already 30
});

test("a lower max clamps a damaged value", () => {
  const r = planHpUpdate(sys({ value: 20, max: 20 }), { value: 30, max: 40 });
  assert.equal(r.hpValue, 20);
});

test("a lower max brings a full actor down to it", () => {
  const r = planHpUpdate(sys({ value: 20, max: 20 }), { value: 40, max: 40 });
  assert.equal(r.hpValue, 20);
});

test("no hp in the patch leaves hp alone", () => {
  const input = { other: 1 };
  const r = planHpUpdate(input, { value: 5, max: 40 });
  assert.equal(r.system, input);
  assert.equal(r.hpValue, null);
  const noHp = planHpUpdate({ attributes: { ac: { value: 3 } } }, { value: 5, max: 40 });
  assert.equal(noHp.hpValue, null);
  assert.deepEqual(noHp.system, { attributes: { ac: { value: 3 } } });
});

test("an unreadable current hp leaves the patch as sent; input is not mutated", () => {
  const input = sys({ value: 45, max: 45 });
  const r = planHpUpdate(input, undefined);
  assert.equal(r.system, input);
  assert.equal(r.hpValue, null);
  planHpUpdate(input, { value: 40, max: 40 });
  assert.deepEqual(input.attributes.hp, { value: 45, max: 45 });
});

function worldWith(hp) {
  const updates = [];
  const actor = { id: "A1", flags: { "quest-board": { link: "L1" } }, system: { attributes: { hp } } };
  const applier = createApplier({
    actors: () => [actor],
    getActor: (id) => (id === "A1" ? actor : null),
    createActor: async () => { throw new Error("no"); },
    updateActor: async (a, patch) => { updates.push(patch); return a; },
    fromCompendium: async () => null,
    log: { debug() {} },
  });
  return { updates, applier };
}
const frame = (hp) => ({
  id: "u1", kind: "update_actor",
  payload: { document_id: "A1", document: { name: "N", system: { attributes: { hp } }, flags: { "quest-board": { link: "L1" } } } },
});

test("update_actor writes max first, then the value", async () => {
  const w = worldWith({ value: 40, max: 40 });
  const r = await w.applier.apply(frame({ value: 45, max: 45 }));
  assert.equal(r.ok, true);
  assert.equal(w.updates.length, 2);
  assert.deepEqual(w.updates[0].system.attributes.hp, { max: 45 });
  assert.deepEqual(w.updates[1], { "system.attributes.hp.value": 45 });
});

test("update_actor makes no second update when the value is already right", async () => {
  const w = worldWith({ value: 30, max: 40 });
  await w.applier.apply(frame({ value: 45, max: 45 }));
  assert.equal(w.updates.length, 1);
});
