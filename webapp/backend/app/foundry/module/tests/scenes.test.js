import { test } from "node:test";
import assert from "node:assert/strict";
import { createApplier, KINDS } from "../scripts/apply.js";
import { createScenes, renamed, MAX_SCENES, MAX_FRAME_BYTES, DEBOUNCE_MS } from "../scripts/scenes.js";
import { createWhispers } from "../scripts/whispers.js";

// ---- view_scene: show a map to this GM, never activate it -----------------------

function viewWorld({ has = ["S1", "S2"] } = {}) {
  const w = { viewed: [], activated: [], logs: [] };
  const scene = (id) => ({
    id,
    view: async () => { w.viewed.push(id); },
    activate: async () => { w.activated.push(id); },
  });
  w.scenes = new Map(has.map((id) => [id, scene(id)]));
  w.deps = {
    viewScene: async (id) => {
      const s = w.scenes.get(id);
      if (!s) return false;
      await s.view();
      return true;
    },
    log: { debug: (...a) => w.logs.push(a) },
  };
  w.applier = createApplier(w.deps);
  return w;
}
const view = (payload, id = "v1") => ({ id, kind: "view_scene", payload });

test("view_scene is an allowed kind", () => {
  assert.ok(KINDS.includes("view_scene"));
});

test("view_scene calls view() on the scene and never activate()", async () => {
  const w = viewWorld();
  const out = await w.applier.apply(view({ scene_id: "S2" }));
  assert.equal(out.ok, true);
  assert.deepEqual(out.frame.result, { document_id: "S2" });
  assert.deepEqual(w.viewed, ["S2"]);
  assert.deepEqual(w.activated, []);
});

test("view_scene for a scene the world no longer has fails, and moves nothing", async () => {
  const w = viewWorld();
  const out = await w.applier.apply(view({ scene_id: "GONE" }));
  assert.equal(out.ok, false);
  assert.equal(out.frame.error_code, "foundry_error");
  assert.deepEqual(w.viewed, []);
  assert.deepEqual(w.activated, []);
});

test("view_scene refuses a missing or malformed scene id", async () => {
  const w = viewWorld();
  for (const payload of [{}, { scene_id: 5 }, { scene_id: "../x" }, { scene_id: "" }]) {
    const out = await w.applier.apply(view(payload, `v-${JSON.stringify(payload)}`));
    assert.equal(out.ok, false);
    assert.equal(out.frame.error_code, "invalid");
  }
  assert.deepEqual(w.viewed, []);
});

test("view_scene is refused by a module with no way to show a scene", async () => {
  const applier = createApplier({ log: { debug() {} } });
  const out = await applier.apply(view({ scene_id: "S1" }));
  assert.equal(out.ok, false);
  assert.equal(out.frame.error_code, "not_allowed");
});

test("a shown map says nothing in the chat (D20)", async () => {
  const msgs = [];
  const timers = [];
  const w = createWhispers({
    setTimeout: (fn) => { timers.push(fn); return timers.length; },
    clearTimeout() {},
    isHolder: () => true,
    gmIds: () => ["g1"],
    gmPresent: () => true,
    createMessage: async (m) => { msgs.push(m); },
    t: (k) => k,
    log: { debug() {} },
  });
  w.result({ kind: "view_scene", name: "The coast road", ok: true });
  for (const fn of timers.splice(0)) fn();
  assert.deepEqual(msgs, []);
});

// ---- the world's maps ------------------------------------------------------------

function scenesEnv({ holder = true, list = [{ id: "S1", name: "Coast road" }, { id: "S2", name: "Halls" }] } = {}) {
  const e = { sent: [], timers: [], holder, list, logs: [] };
  e.s = createScenes({
    scenes: () => e.list,
    send: (f) => e.sent.push(f),
    isHolder: () => e.holder,
    setTimeout: (fn, ms) => { const t = { fn, ms, live: true }; e.timers.push(t); return t; },
    clearTimeout: (t) => { if (t) t.live = false; },
    log: { debug: (...a) => e.logs.push(a) },
  });
  return e;
}
const fire = (e) => { for (const t of e.timers.splice(0)) if (t.live) t.fn(); };

test("the list is sent on connect, as ids and names only", () => {
  const e = scenesEnv({ list: [{ id: "S1", name: "Coast road", img: "x.webp", active: true, tokens: [1] }] });
  assert.equal(e.s.report(), true);
  assert.deepEqual(e.sent, [{ type: "event", name: "scenes", data: { scenes: [{ id: "S1", name: "Coast road" }] } }]);
});

test("a browser that is not the holder reports nothing", () => {
  const e = scenesEnv({ holder: false });
  assert.equal(e.s.report(), false);
  e.s.changed();
  fire(e);
  assert.deepEqual(e.sent, []);
});

test("a burst of creates, renames and deletes is one report", () => {
  const e = scenesEnv();
  e.s.changed();
  e.s.changed();
  e.s.changed();
  assert.equal(e.timers.filter((t) => t.live).length, 1);
  assert.equal(e.timers.at(-1).ms, DEBOUNCE_MS);
  fire(e);
  assert.equal(e.sent.length, 1);
  e.list = [{ id: "S2", name: "Halls" }];
  e.s.changed();
  fire(e);
  assert.deepEqual(e.sent.at(-1).data.scenes, [{ id: "S2", name: "Halls" }]);
});

test("reset drops a pending report", () => {
  const e = scenesEnv();
  e.s.changed();
  e.s.reset();
  fire(e);
  assert.deepEqual(e.sent, []);
});

test("a scene with a bad id is left out, and the list is capped", () => {
  const e = scenesEnv({ list: [{ id: "ok1", name: "A" }, { id: "bad id!", name: "B" }, { id: 7, name: "C" }, null] });
  assert.deepEqual(e.s.frame().data.scenes, [{ id: "ok1", name: "A" }]);
  const many = Array.from({ length: MAX_SCENES + 40 }, (_, i) => ({ id: `s${i}`, name: "n" }));
  const big = scenesEnv({ list: many });
  assert.equal(big.s.frame().data.scenes.length, MAX_SCENES);
});

test("the frame stays under the transport cap", () => {
  const long = "x".repeat(200);
  const many = Array.from({ length: MAX_SCENES }, (_, i) => ({ id: `s${i}`, name: long }));
  const e = scenesEnv({ list: many });
  assert.ok(new TextEncoder().encode(JSON.stringify(e.s.frame())).length <= MAX_FRAME_BYTES);
});

test("only a change of name counts as a rename", () => {
  assert.equal(renamed({ name: "New" }), true);
  assert.equal(renamed({ active: true }), false);
  assert.equal(renamed(null), false);
});
