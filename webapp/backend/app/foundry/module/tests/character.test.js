import { test } from "node:test";
import assert from "node:assert/strict";
import { checkSpec, cleanDeep, pick, readActor, classifyChange, createCharacters, PLAY_QUIET_MS, BUILD_QUIET_MS, PLAY_FRAME_BYTES } from "../scripts/character.js";

const getProperty = (doc, path) => path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), doc);

const SPEC = {
  paths: [{ path: "name" }, { path: "system.attributes.hp.value" }, { path: "system.details.languages.value", deep: true }],
  item_paths: [{ path: "_id" }, { path: "type" }, { path: "system.quantity" }, { path: "system.slots", deep: true }],
  item_types: ["condition", "consumable", "spellcastingEntry"],
};

function world() {
  const actor = {
    id: "A1",
    name: "Seelah",
    system: { attributes: { hp: { value: 30 } }, details: { languages: { value: ["common", "celestial"] } }, secret: "never sent" },
    items: { contents: [] },
  };
  actor.items.contents.push({ _id: "I1", type: "consumable", name: "Potion", system: { quantity: 2 }, parent: actor });
  actor.items.contents.push({ _id: "I2", type: "weapon", name: "Sword", system: {}, parent: actor });
  const sent = [];
  const timers = [];
  let holder = true;
  const c = createCharacters({
    getActor: (id) => (id === "A1" ? actor : null),
    getProperty,
    send: (f) => sent.push(f),
    isHolder: () => holder,
    setTimeout: (fn, ms) => { const t = { fn, ms, off: false }; timers.push(t); return t; },
    clearTimeout: (t) => { if (t) t.off = true; },
    log: { debug() {} },
  });
  const run = (ms) => { for (const t of timers.filter((x) => !x.off && x.ms <= ms)) { t.off = true; t.fn(); } };
  return { actor, sent, timers, c, run, setHolder: (v) => { holder = v; } };
}

const WATCH = { type: "request", name: "watch", actors: [{ id: "A1" }], play: SPEC, build: SPEC };

test("a spec is checked: paths, types, counts", () => {
  assert.ok(checkSpec(SPEC));
  assert.equal(checkSpec({ ...SPEC, paths: [{ path: "a b" }] }), null);
  assert.equal(checkSpec({ ...SPEC, paths: [{ path: "1abc" }] }), null);
  assert.equal(checkSpec({ ...SPEC, item_types: ["bad type"] }), null);
  assert.equal(checkSpec({ ...SPEC, paths: Array.from({ length: 81 }, () => ({ path: "a" })) }), null);
  assert.ok(checkSpec({ ...SPEC, paths: [{ path: "_stats.compendiumSource" }, { path: "flags.quest-board.row" }] }));
});

test("only primitives, or deep ones bounded", () => {
  assert.deepEqual(cleanDeep("x".repeat(500)).value.length, 200);
  assert.equal(cleanDeep(Infinity).keep, false);
  assert.equal(cleanDeep(() => 1).keep, false);
  assert.deepEqual(cleanDeep({ a: [1, { b: 2 }] }).value, { a: [1, { b: 2 }] });
  const deep = { a: { b: { c: { d: { e: { f: 1 } } } } } };
  assert.equal(JSON.stringify(cleanDeep(deep).value).includes('"f"'), false);
  assert.equal(Object.keys(cleanDeep(Object.fromEntries(Array.from({ length: 100 }, (_, i) => [`k${i}`, i]))).value).length, 60);
});

test("an object at a non-deep path is dropped; deep ones kept", () => {
  const r = pick({ a: { b: 1 }, n: 2 }, [{ path: "a" }, { path: "n" }, { path: "a", deep: true }], getProperty);
  assert.deepEqual(r, { a: { b: 1 }, n: 2 });
  assert.deepEqual(pick({ a: { b: 1 } }, [{ path: "a" }], getProperty), {});
});

test("an actor is read through the paths and the item types it was sent", () => {
  const { actor } = world();
  const r = readActor(actor, checkSpec(SPEC), getProperty);
  assert.equal(r.name, "Seelah");
  assert.equal(r.system.attributes.hp.value, 30);
  assert.equal(r.system.secret, undefined);
  assert.equal(r.items.length, 1); // the sword is not a listed type
  assert.deepEqual(r.items[0], { _id: "I1", type: "consumable", system: { quantity: 2 } });
});

test("a change is classified by its keys", () => {
  assert.deepEqual(classifyChange({ system: { attributes: { hp: { value: 1 } } } }), { play: true, build: false });
  assert.deepEqual(classifyChange({ system: { details: { level: { value: 6 } } } }), { play: false, build: true });
  assert.deepEqual(classifyChange({ "system.resources.focus.value": 1 }), { play: true, build: false });
  assert.deepEqual(classifyChange({ name: "x" }), { play: false, build: true });
  assert.deepEqual(classifyChange(null), { play: false, build: false });
});

test("a watch request sends a full snapshot of every watched actor, play then build", () => {
  const { c, sent } = world();
  assert.equal(c.watch(WATCH), true);
  assert.equal(sent[0].name, "character_play");
  assert.equal(sent[0].data.actors[0].id, "A1");
  assert.equal(sent[1].name, "character_build");
  assert.equal(sent[1].data.id, "A1");
});

test("a request that is not a watch is not handled; a bad one is refused without sending", () => {
  const { c, sent } = world();
  assert.equal(c.watch({ name: "actors" }), false);
  assert.equal(c.watch({ ...WATCH, actors: [{ id: "bad id!" }] }), true);
  assert.equal(c.watch({ ...WATCH, play: { ...SPEC, paths: [{ path: "x y" }] } }), true);
  assert.equal(sent.length, 0);
});

test("only the holder watches", () => {
  const { c, sent, setHolder } = world();
  setHolder(false);
  c.watch(WATCH);
  assert.equal(sent.length, 0);
});

test("a play change is sent after the quiet, once, however many changes", () => {
  const { c, sent, actor, run, timers } = world();
  c.watch(WATCH);
  sent.length = 0;
  c.onUpdateActor(actor, { system: { attributes: { hp: { value: 20 } } } });
  c.onUpdateActor(actor, { system: { attributes: { hp: { value: 10 } } } });
  actor.system.attributes.hp.value = 10;
  assert.equal(sent.length, 0);
  assert.equal(timers.filter((t) => !t.off && t.ms === PLAY_QUIET_MS).length, 1);
  run(PLAY_QUIET_MS);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].data.actors[0].actor.system.attributes.hp.value, 10);
});

test("an embedded change of a play type is play; of another type is build, after 30 s", () => {
  const { c, sent, actor, run } = world();
  c.watch(WATCH);
  sent.length = 0;
  c.onItem({ type: "consumable", parent: actor });
  run(PLAY_QUIET_MS);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].name, "character_play");
  sent.length = 0;
  c.onItem({ type: "spellcastingEntry", parent: actor }); // listed for play too
  run(PLAY_QUIET_MS);
  assert.equal(sent[0].name, "character_play");
});

test("an item that came or went is play and build; a count that moved is play alone (#1770)", () => {
  const { c, sent, actor, run } = world();
  c.watch({ ...WATCH, build: { ...SPEC, item_types: ["consumable"] } });
  sent.length = 0;
  c.onItem({ type: "consumable", parent: actor }, false);
  run(BUILD_QUIET_MS);
  assert.deepEqual(sent.map((s) => s.name), ["character_play"]);
  sent.length = 0;
  c.onItem({ type: "consumable", parent: actor }, true);
  run(BUILD_QUIET_MS);
  assert.deepEqual(sent.map((s) => s.name), ["character_play", "character_build"]);
});

test("a build change waits 30 s of quiet and is reported, not applied", () => {
  const { c, sent, actor, run } = world();
  const build = { ...SPEC, item_types: ["feat"] };
  c.watch({ ...WATCH, build });
  sent.length = 0;
  c.onItem({ type: "feat", parent: actor });
  run(PLAY_QUIET_MS);
  assert.equal(sent.length, 0);
  run(BUILD_QUIET_MS);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].name, "character_build");
});

test("an actor that is not watched is ignored", () => {
  const { c, sent, run } = world();
  c.watch(WATCH);
  sent.length = 0;
  c.onUpdateActor({ id: "OTHER" }, { system: { attributes: { hp: { value: 1 } } } });
  c.onItem({ type: "consumable", parent: { id: "OTHER" } });
  run(BUILD_QUIET_MS);
  assert.equal(sent.length, 0);
});

test("losing the holder drops pending frames", () => {
  const { c, sent, actor, run, setHolder } = world();
  c.watch(WATCH);
  sent.length = 0;
  c.onUpdateActor(actor, { system: { attributes: { hp: { value: 1 } } } });
  setHolder(false);
  run(PLAY_QUIET_MS);
  assert.equal(sent.length, 0);
  c.reset();
  c.onUpdateActor(actor, { system: { attributes: { hp: { value: 1 } } } });
  assert.equal(sent.length, 0);
});

test("a deleted actor is reported gone and no longer watched", () => {
  const { c, sent, actor } = world();
  c.watch(WATCH);
  sent.length = 0;
  c.onDeleteActor(actor);
  assert.deepEqual(sent, [{ type: "event", name: "character_gone", data: { id: "A1" } }]);
  c.onUpdateActor(actor, { system: { attributes: { hp: { value: 1 } } } });
  assert.equal(sent.length, 1);
});

/** *n* items of *type*, about 120 bytes each. */
const many = (actor, type, n) => Array.from({ length: n }, (_, i) => ({ _id: `${type}${i}`, type, system: { quantity: i, slots: { x: "y".repeat(100) } }, parent: actor }));
const SPELLS = { ...SPEC, item_types: [...SPEC.item_types, "spell"] };
const size = (f) => new TextEncoder().encode(JSON.stringify(f)).length;

test("an actor over the cap by itself is left out, never an oversized frame", () => {
  const { c, sent, actor } = world();
  actor.items.contents = many(actor, "consumable", 400);
  c.watch(WATCH);
  assert.equal(sent.find((f) => f.name === "character_play"), undefined);
});

test("an actor over the cap doesn't hold back the ones after it", () => {
  const sent = [];
  const make = (id, n) => {
    const a = { id, name: id, system: { attributes: { hp: { value: 1 } } }, items: { contents: [] } };
    a.items.contents = many(a, "consumable", n);
    return a;
  };
  const actors = { A1: make("A1", 400), A2: make("A2", 1) };
  const c = createCharacters({
    getActor: (id) => actors[id], getProperty, send: (f) => sent.push(f), isHolder: () => true,
    setTimeout: () => 1, clearTimeout() {}, log: { debug() {} },
  });
  c.watch({ ...WATCH, actors: [{ id: "A1" }, { id: "A2" }] });
  const plays = sent.filter((f) => f.name === "character_play");
  assert.deepEqual(plays.flatMap((f) => f.data.actors.map((a) => a.id)), ["A2"]);
});

test("an actor over the cap goes without its spells", () => {
  const { c, sent, actor } = world();
  actor.items.contents.push(...many(actor, "spell", 400));
  c.watch({ ...WATCH, play: SPELLS });
  const plays = sent.filter((f) => f.name === "character_play");
  assert.equal(plays.length, 1);
  const got = plays[0].data.actors[0].actor;
  assert.equal(got.system.attributes.hp.value, 30);
  assert.deepEqual(got.items.map((i) => i.type), ["consumable"]);
});

test("actors that don't fit one frame go in several", () => {
  const sent = [];
  const ids = ["A1", "A2", "A3", "A4"];
  const actors = Object.fromEntries(ids.map((id) => {
    const a = { id, name: id, system: { attributes: { hp: { value: 1 } } }, items: { contents: [] } };
    a.items.contents = many(a, "consumable", 40);
    return [id, a];
  }));
  const c = createCharacters({
    getActor: (id) => actors[id], getProperty, send: (f) => sent.push(f), isHolder: () => true,
    setTimeout: () => 1, clearTimeout() {}, log: { debug() {} },
  });
  c.watch({ ...WATCH, actors: ids.map((id) => ({ id })) });
  const plays = sent.filter((f) => f.name === "character_play");
  assert.ok(plays.length > 1);
  assert.ok(plays.every((f) => size(f) <= PLAY_FRAME_BYTES));
  assert.deepEqual(plays.flatMap((f) => f.data.actors.map((a) => a.id)), ids);
});

test("a change to a spell reports the build too", () => {
  const { c, sent, run, actor } = world();
  c.watch({ ...WATCH, play: SPELLS, build: SPELLS });
  sent.length = 0;
  c.onItem({ type: "spell", parent: actor });
  run(BUILD_QUIET_MS);
  assert.deepEqual(sent.map((f) => f.name).sort(), ["character_build", "character_play"]);
});

test("never logs a name or a value", () => {
  const logged = [];
  const actor = { id: "A1", name: "Secret Name", system: {}, items: [] };
  const c = createCharacters({
    getActor: () => actor, getProperty, send() {}, isHolder: () => true,
    setTimeout: () => 1, clearTimeout() {},
    log: { debug: (m) => logged.push(m) },
  });
  c.watch({ ...WATCH, actors: [{ id: "bad id" }] });
  assert.ok(logged.every((m) => !m.includes("Secret")));
});

test("readBuild checks the spec it is given", () => {
  const { c, actor } = world();
  assert.equal(c.readBuild(actor, { paths: [{ path: "bad path" }] }), null);
  assert.equal(c.readBuild(actor, SPEC).actor.name, "Seelah");
});

test("an actor deleted while nobody was connected is reported gone on the next watch (#1776)", () => {
  const { c, sent } = world();
  c.watch({ ...WATCH, actors: [{ id: "A1" }, { id: "Agone" }] });
  assert.deepEqual(sent[0], { type: "event", name: "character_gone", data: { id: "Agone" } });
  assert.equal(c.isWatched("Agone"), false);
  assert.equal(c.isWatched("A1"), true);
});
