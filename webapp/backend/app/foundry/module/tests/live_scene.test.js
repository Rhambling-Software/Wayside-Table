import { test } from "node:test";
import assert from "node:assert/strict";
import { createApplier } from "../scripts/apply.js";

// Send to the live scene (D384, #152): a create_actor or update_actor that
// carries `place_token` also puts a hidden token on the map this GM is viewing.

function world({ scene = "default" } = {}) {
  const w = { actors: [], n: 0, creates: [], placed: [], activated: [], viewed: [] };
  const made = {
    id: "S1",
    name: "Coast road",
    dimensions: { sceneX: 200, sceneY: 100, sceneWidth: 4000, sceneHeight: 3000 },
    tokens: [],
    activate: async () => w.activated.push("S1"),
    view: async () => w.viewed.push("S1"),
  };
  w.scene = scene === "default" ? made : scene;
  w.deps = {
    actors: () => w.actors,
    getActor: (id) => w.actors.find((a) => a.id === id) ?? null,
    createActor: async (data) => {
      const a = { id: `A${++w.n}`, uuid: `Actor.A${w.n}`, ...data };
      w.creates.push(data);
      w.actors.push(a);
      return a;
    },
    updateActor: async (actor, patch) => Object.assign(actor, patch),
    fromCompendium: async () => null,
    viewedScene: () => w.scene,
    placeToken: async (scene, actor, data) => {
      const token = { id: `T${w.placed.length + 1}`, actorId: actor.id, flags: data.flags };
      w.placed.push({ sceneId: scene.id, actorId: actor.id, ...data });
      scene.tokens.push(token);
      return token;
    },
    log: { debug() {} },
  };
  w.applier = createApplier(w.deps);
  return w;
}

const doc = (over = {}) => ({ name: "Odile Marsh", type: "npc", flags: { "quest-board": { link: "L1" } }, ...over });
const create = (id = "c1", extra = { place_token: true }) => ({ id, kind: "create_actor", payload: { document: doc(), compendium: null, ...extra } });
const update = (id, extra = { place_token: true }) => ({ id, kind: "update_actor", payload: { document_id: "A1", document: doc(), ...extra } });

test("a hidden token goes at the centre of the viewed scene, and the result names the scene", async () => {
  const w = world();
  const r = await w.applier.apply(create());
  assert.equal(r.ok, true);
  assert.equal(r.frame.result.document_id, "A1");
  assert.equal(r.frame.result.placed, true);
  assert.equal(r.frame.result.scene_id, "S1");
  assert.equal(r.frame.result.scene_name, "Coast road");
  assert.equal(w.placed.length, 1);
  assert.equal(w.placed[0].hidden, true);
  assert.equal(w.placed[0].actorId, "A1");
  assert.equal(w.placed[0].x, 200 + 2000);
  assert.equal(w.placed[0].y, 100 + 1500);
  assert.equal(w.placed[0].flags["quest-board"].command, "c1");
});

test("a scene known only by its width and height is centred on them", async () => {
  const w = world({ scene: { id: "S2", name: "Cellar", width: 1000, height: 600, tokens: [] } });
  const r = await w.applier.apply(create());
  assert.equal(r.frame.result.placed, true);
  assert.deepEqual([w.placed[0].x, w.placed[0].y], [500, 300]);
});

test("every send adds a new token, an update included", async () => {
  const w = world();
  await w.applier.apply(create("c1"));
  await w.applier.apply(update("c2"));
  await w.applier.apply(update("c3"));
  assert.equal(w.creates.length, 1);
  assert.equal(w.placed.length, 3);
  assert.deepEqual(w.scene.tokens.map((t) => t.flags["quest-board"].command), ["c1", "c2", "c3"]);
});

test("a retry of the same command adds no second token", async () => {
  const w = world();
  await w.applier.apply(create("c1"));
  const again = await w.applier.apply(create("c1"));
  assert.equal(again.frame.result.duplicate, true);
  assert.equal(again.frame.result.placed, true);
  assert.equal(w.placed.length, 1);
});

test("with no scene viewed the actor is still made and the result says it was not placed", async () => {
  const w = world({ scene: null });
  const r = await w.applier.apply(create());
  assert.equal(r.ok, true);
  assert.equal(w.creates.length, 1);
  assert.equal(r.frame.result.placed, false);
  assert.equal(r.frame.result.scene_id, undefined);
  assert.equal(w.placed.length, 0);
});

test("a command without the flag places nothing and reports nothing about a scene", async () => {
  const w = world();
  const r = await w.applier.apply(create("c1", {}));
  assert.equal(r.ok, true);
  assert.equal("placed" in r.frame.result, false);
  assert.equal(w.placed.length, 0);
});

test("a module that cannot place a token still makes the actor", async () => {
  const w = world();
  delete w.deps.placeToken;
  const r = await createApplier(w.deps).apply(create());
  assert.equal(r.ok, true);
  assert.equal(r.frame.result.placed, false);
});

test("it never activates or views a scene, and moves no one", async () => {
  const w = world();
  await w.applier.apply(create("c1"));
  await w.applier.apply(update("c2"));
  assert.deepEqual(w.activated, []);
  assert.deepEqual(w.viewed, []);
});

test("a flag on a journal command is ignored", async () => {
  const w = world();
  const r = await w.applier.apply({ id: "j1", kind: "create_journal", payload: { place_token: true } });
  assert.equal(r.ok, false);
  assert.equal(w.placed.length, 0);
});
