import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createLink } from "../scripts/link.js";
import { createApplier, sceneEvent } from "../scripts/apply.js";
import { createWhispers, DOWN_AFTER_MS } from "../scripts/whispers.js";

const TOKEN = "tok-SECRET-1";
const PAYLOAD_TEXT = "PAYLOAD-SECRET-TEXT";

class FakeSocket {
  static instances = [];
  constructor(url) { this.url = url; this.readyState = 0; this.sent = []; FakeSocket.instances.push(this); }
  send(data) { this.sent.push(JSON.parse(data)); }
  close() { this.readyState = 3; }
  open() { this.readyState = 1; this.onopen?.(); }
  receive(frame) { this.onmessage?.({ data: JSON.stringify(frame) }); }
  drop(code) { this.readyState = 3; this.onclose?.({ code }); }
}

function world() {
  const w = { actors: [], n: 0, logs: [], creates: [], updates: [] };
  w.deps = {
    actors: () => w.actors,
    getActor: (id) => w.actors.find((a) => a.id === id) ?? null,
    createActor: async (data) => {
      const a = { id: `A${++w.n}`, uuid: `Actor.A${w.n}`, flags: data.flags, ...data };
      w.creates.push(data);
      w.actors.push(a);
      return a;
    },
    updateActor: async (actor, patch) => { w.updates.push(patch); Object.assign(actor, patch); return actor; },
    fromCompendium: async () => null,
    log: { debug: (...a) => w.logs.push(a) },
  };
  w.applier = createApplier(w.deps);
  return w;
}

const doc = (over = {}) => ({
  name: "Aldous", type: "npc", system: { x: 1 }, flags: { "quest-board": { link: "L1" } }, ...over,
});
const create = (id = "c1", payload = { document: doc(), compendium: null }) => ({ id, kind: "create_actor", payload });

test("create_actor creates once and replies with id and uuid", async () => {
  const w = world();
  const r = await w.applier.apply(create());
  assert.equal(r.frame.type, "result");
  assert.equal(r.frame.ok, true);
  assert.deepEqual(r.frame.result, { document_id: "A1", uuid: "Actor.A1", duplicate: false, created: true, from_compendium: false });
  assert.equal(w.creates[0].flags["quest-board"].command, "c1");
  assert.equal(w.creates[0].flags["quest-board"].link, "L1");
});

test("a duplicate command id gives no second create", async () => {
  const w = world();
  await w.applier.apply(create());
  const r = await w.applier.apply(create());
  assert.equal(w.creates.length, 1);
  assert.equal(r.frame.result.duplicate, true);
  assert.equal(r.frame.result.document_id, "A1");
});

test("a different command with the same link is reported done, not created again", async () => {
  const w = world();
  await w.applier.apply(create("c1"));
  const r = await w.applier.apply(create("c2"));
  assert.equal(w.creates.length, 1);
  assert.equal(r.frame.result.duplicate, true);
});

test("concurrent repeats of one id create once", async () => {
  const w = world();
  const [a, b] = await Promise.all([w.applier.apply(create()), w.applier.apply(create())]);
  assert.equal(w.creates.length, 1);
  assert.ok(a || b);
  assert.ok(!(a && b));
});

test("a bad kind is refused", async () => {
  const w = world();
  const r = await w.applier.apply({ id: "c1", kind: "run_macro", payload: {} });
  assert.equal(r.frame.ok, false);
  assert.equal(r.frame.error_code, "not_allowed");
  assert.ok(r.frame.error.length > 0);
  assert.equal(w.creates.length, 0);
});

test("a bad document type is refused", async () => {
  const w = world();
  const a = await w.applier.apply(create("c1", { document_type: "Macro", document: doc() }));
  assert.equal(a.frame.error_code, "not_allowed");
  const b = await w.applier.apply(create("c2", { document: doc({ type: "character" }) }));
  assert.equal(b.frame.error_code, "not_allowed");
  assert.equal(w.creates.length, 0);
});

test("malformed payloads and unsafe images are refused as invalid", async () => {
  const w = world();
  assert.equal((await w.applier.apply({ id: "a", kind: "create_actor", payload: null })).frame.error_code, "invalid");
  assert.equal((await w.applier.apply(create("b", { document: doc({ img: "javascript:alert(1)" }) }))).frame.error_code, "invalid");
  assert.equal((await w.applier.apply(create("c", { document: doc({ img: "data:image/png;base64,AA" }) }))).frame.error_code, "invalid");
  assert.equal((await w.applier.apply(create("d", { document: doc({ img: "systems/pf2e/x.webp" }) }))).frame.ok, true);
});

test("a Foundry error becomes foundry_error, truncated to 500", async () => {
  const w = world();
  w.deps.createActor = async () => { throw new Error("x".repeat(900)); };
  const r = await createApplier(w.deps).apply(create());
  assert.equal(r.frame.error_code, "foundry_error");
  assert.equal(r.frame.error.length, 500);
});

test("update writes only name, img and system", async () => {
  const w = world();
  await w.applier.apply(create());
  const r = await w.applier.apply({
    id: "u1", kind: "update_actor",
    payload: { document_id: "A1", document: doc({ name: "Renamed", img: "https://x/y.png", ownership: { default: 3 }, folder: "f", flags: { "quest-board": { link: "L1" }, other: 1 } }) },
  });
  assert.equal(r.frame.ok, true);
  assert.deepEqual(r.frame.result, { document_id: "A1", uuid: "Actor.A1", duplicate: false, created: false, from_compendium: false });
  assert.deepEqual(Object.keys(w.updates[0]).sort(), ["img", "name", "system"]);
});

test("update falls back to the link flag when the id is gone", async () => {
  const w = world();
  await w.applier.apply(create());
  const r = await w.applier.apply({ id: "u1", kind: "update_actor", payload: { document_id: "GONE", document: doc({ name: "N2" }) } });
  assert.equal(r.frame.result.document_id, "A1");
  assert.equal(r.frame.result.created, false);
  assert.equal(w.creates.length, 1);
});

test("update creates a new actor when the id and link are both gone", async () => {
  const w = world();
  const r = await w.applier.apply({ id: "u1", kind: "update_actor", payload: { document_id: "GONE", document: doc() } });
  assert.equal(r.frame.ok, true);
  assert.equal(r.frame.result.created, true);
  assert.equal(w.creates.length, 1);
  // and the retry of that same command does not make another
  const again = await w.applier.apply({ id: "u1", kind: "update_actor", payload: { document_id: "GONE", document: doc() } });
  assert.equal(again.frame.result.duplicate, true);
  assert.equal(w.creates.length, 1);
});

test("update refuses an actor Wayside Table did not make", async () => {
  const w = world();
  w.actors.push({ id: "MINE", flags: {} });
  const r = await w.applier.apply({ id: "u1", kind: "update_actor", payload: { document_id: "MINE", document: doc() } });
  assert.equal(r.frame.error_code, "not_allowed");
  assert.equal(w.updates.length, 0);
});

test("the compendium path imports and applies the name, and falls back when absent", async () => {
  const w = world();
  w.deps.fromCompendium = async () => ({ _id: "zz", name: "Goblin", type: "npc", system: { hp: 5 }, ownership: { default: 3 } });
  const ok = await createApplier(w.deps).apply(create("c1", { document: doc({ name: "Boss" }), compendium: { pack: "pf2e.pathfinder-bestiary", id: "abc123" } }));
  assert.equal(ok.frame.result.from_compendium, true);
  assert.equal(w.creates[0].name, "Boss");
  assert.equal(w.creates[0].system.hp, 5);
  assert.equal(w.creates[0]._id, undefined);
  assert.equal(w.creates[0].ownership, undefined);
  w.deps.fromCompendium = async () => null;
  const fb = await createApplier(w.deps).apply(create("c2", { document: doc({ flags: { "quest-board": { link: "L9" } } }), compendium: { pack: "pf2e.pathfinder-bestiary", id: "abc123" } }));
  assert.equal(fb.frame.result.from_compendium, false);
  assert.equal(fb.frame.result.created, true);
});

test("a malformed compendium reference is refused", async () => {
  const w = world();
  const r = await w.applier.apply(create("c1", { document: doc(), compendium: { pack: "../x", id: "a" } }));
  assert.equal(r.frame.error_code, "invalid");
});

test("sceneEvent frames only an activation", () => {
  assert.deepEqual(sceneEvent({ id: "s1", name: "Cellar" }, { active: true }), { type: "event", name: "scene_activated", data: { id: "s1", name: "Cellar" } });
  assert.equal(sceneEvent({ id: "s1", name: "Cellar" }, { active: false }), null);
  assert.equal(sceneEvent({ id: "s1", name: "Cellar" }, { name: "x" }), null);
});

// ---- whispers ---------------------------------------------------------------

function whisperEnv({ gms = ["g1", "g2"], holder = true, gmPresent = true } = {}) {
  const e = { timers: [], msgs: [], holder, logs: [] };
  e.w = createWhispers({
    setTimeout: (fn, ms) => { const t = { fn, ms, live: true }; e.timers.push(t); return t; },
    clearTimeout: (t) => { if (t) t.live = false; },
    isHolder: () => e.holder,
    gmIds: () => gms,
    gmPresent: () => gmPresent,
    createMessage: async (m) => { e.msgs.push(m); },
    t: (key, data) => `${key.replace("QUESTBOARD.Whisper.", "")}|${JSON.stringify(data)}`,
    log: { debug: (...a) => e.logs.push(a) },
  });
  e.fire = (ms) => { const t = e.timers.filter((x) => x.live && (ms === undefined || x.ms === ms)).at(-1); t.live = false; t.fn(); };
  return e;
}
const flushed = () => new Promise((r) => setImmediate(r));

test("an arrival whispers to GMs only", async () => {
  const e = whisperEnv();
  e.w.result({ kind: "create_actor", name: "Aldous", ok: true });
  e.fire();
  await flushed();
  assert.equal(e.msgs.length, 1);
  assert.deepEqual(e.msgs[0].whisper, ["g1", "g2"]);
  assert.match(e.msgs[0].content, /^Arrived/);
  // Flagged as ours, so the play record never mistakes a notice for table talk.
  assert.deepEqual(e.msgs[0].flags, { "quest-board": { notice: true } });
});

test("with no GM id there is no whisper at all (never everyone)", async () => {
  const e = whisperEnv({ gms: [] });
  e.w.result({ kind: "create_actor", name: "A", ok: true });
  e.fire();
  await flushed();
  assert.equal(e.msgs.length, 0);
});

test("a non-holder never whispers", async () => {
  const e = whisperEnv({ holder: false });
  e.w.result({ kind: "create_actor", name: "A", ok: true });
  e.fire();
  await flushed();
  assert.equal(e.msgs.length, 0);
});

test("names and errors are escaped in the chat HTML", async () => {
  const e = whisperEnv();
  e.w.result({ kind: "create_actor", name: "<b>x</b>", ok: false, error: "a & b" });
  e.fire();
  await flushed();
  assert.match(e.msgs[0].content, /^Failed/);
  assert.ok(!e.msgs[0].content.includes("<b>"));
  assert.ok(e.msgs[0].content.includes("&amp;"));
});

test("a backlog of old commands gets one whisper, fresh ones their own", async () => {
  const e = whisperEnv();
  for (const n of ["a", "b", "c"]) e.w.result({ kind: "create_actor", name: n, ok: true, waitedMs: 120_000 });
  e.w.result({ kind: "update_actor", name: "fresh", ok: true, waitedMs: 0 });
  e.fire();
  await flushed();
  const kinds = e.msgs.map((m) => m.content.split("|")[0]);
  assert.deepEqual(kinds.sort(), ["Backlog", "Updated"]);
  assert.ok(e.msgs.find((m) => m.content.startsWith("Backlog")).content.includes('"count":"3"'));
});

test("one old command is a normal arrival, not a backlog", async () => {
  const e = whisperEnv();
  e.w.result({ kind: "create_actor", name: "a", ok: true, waitedMs: 120_000 });
  e.fire();
  await flushed();
  assert.match(e.msgs[0].content, /^Arrived/);
});

test("paired whispers once this browser is the holder; a standby drops it", async () => {
  const e = whisperEnv();
  e.w.paired("Amberwake");
  e.w.holderChanged(true);
  await flushed();
  assert.match(e.msgs[0].content, /^Paired.*Amberwake/);
  const f = whisperEnv();
  f.w.paired("Amberwake");
  f.w.holderChanged(false);
  f.w.holderChanged(true);
  await flushed();
  assert.equal(f.msgs.length, 0);
});

test("unpaired whispers only from the holder", async () => {
  const e = whisperEnv();
  e.w.unpaired(true);
  e.w.unpaired(false);
  await flushed();
  assert.equal(e.msgs.length, 1);
  assert.match(e.msgs[0].content, /^Unpaired/);
});

test("down whispers once after 5 minutes, not before, not again until back", async () => {
  const e = whisperEnv();
  e.w.lost();
  assert.equal(e.timers.at(-1).ms, DOWN_AFTER_MS);
  assert.equal(e.msgs.length, 0);
  e.fire(DOWN_AFTER_MS);
  await flushed();
  assert.equal(e.msgs.length, 1);
  assert.match(e.msgs[0].content, /^Down.*"minutes":"5"/);
  e.w.lost(); // dropped again, still not back
  assert.equal(e.timers.filter((t) => t.live).length, 0);
  e.w.holderChanged(true); // back
  e.w.lost();
  e.fire(DOWN_AFTER_MS);
  await flushed();
  assert.equal(e.msgs.length, 2);
});

test("a routine reconnect within 5 minutes says nothing", async () => {
  const e = whisperEnv();
  e.w.lost();
  e.w.holderChanged(true);
  assert.equal(e.timers.filter((t) => t.live && t.ms === DOWN_AFTER_MS).length, 0);
  await flushed();
  assert.equal(e.msgs.length, 0);
});

test("a handoff (standby) or stop cancels the down timer", async () => {
  const e = whisperEnv();
  e.w.lost();
  e.w.holderChanged(false);
  assert.equal(e.timers.filter((t) => t.live).length, 0);
  e.w.lost();
  e.w.stopped();
  assert.equal(e.timers.filter((t) => t.live).length, 0);
});

test("no down whisper when no GM is in the world", async () => {
  const e = whisperEnv({ gmPresent: false });
  e.w.lost();
  e.fire(DOWN_AFTER_MS);
  await flushed();
  assert.equal(e.msgs.length, 0);
});

// ---- through the link ---------------------------------------------------------

function linked({ holder = true } = {}) {
  FakeSocket.instances = [];
  const w = world();
  const env = { w, timers: [], logs: [], msgs: [], token: TOKEN };
  const whispers = createWhispers({
    setTimeout: (fn, ms) => { const t = { fn, ms, live: true }; env.timers.push(t); return t; },
    clearTimeout: (t) => { if (t) t.live = false; },
    isHolder: () => env.link.isHolder,
    gmIds: () => ["g1"],
    gmPresent: () => true,
    createMessage: async (m) => { env.msgs.push(m); },
    t: (k, d) => `${k.replace("QUESTBOARD.Whisper.", "")}|${JSON.stringify(d)}`,
    log: { debug: (...a) => env.logs.push(a) },
  });
  const log = { debug: (...a) => env.logs.push(a) };
  const applier = createApplier({ ...w.deps, log });
  env.link = createLink({
    WebSocket: FakeSocket,
    setTimeout: (fn, ms) => { const t = { fn, ms, live: true }; env.timers.push(t); return t; },
    clearTimeout: (t) => { if (t) t.live = false; },
    now: () => 0,
    url: "wss://qb/ws",
    moduleVersion: "4.8.0",
    isGM: () => true,
    role: () => 4,
    identity: () => ({ world: { id: "w1" }, user: { id: "u1", role: 4 } }),
    getToken: () => env.token,
    setToken: (v) => { env.token = v; },
    setCampaign: () => {},
    onChange: () => {},
    log,
    onCommand: async (frame) => {
      const out = await applier.apply(frame);
      if (!out) return;
      env.link.send(out.frame);
      whispers.result({ kind: out.kind, name: frame.label, ok: out.ok, error: out.error });
    },
    onPaired: (c) => whispers.paired(c),
    onHolder: (h) => whispers.holderChanged(h),
    onLost: () => whispers.lost(),
    onStopped: () => whispers.stopped(),
    onUnpaired: (h) => whispers.unpaired(h),
  });
  env.link.start();
  env.sock = () => FakeSocket.instances.at(-1);
  env.sock().open();
  env.sock().receive({ type: holder ? "holder" : "standby", held_by: "Other" });
  return env;
}

test("a command while on standby is ignored", async () => {
  const e = linked({ holder: false });
  e.sock().receive({ type: "command", id: "c1", kind: "create_actor", label: "A", payload: { document: doc() } });
  await flushed();
  assert.equal(e.w.creates.length, 0);
  assert.equal(e.sock().sent.filter((f) => f.type === "result").length, 0);
});

test("a command to the holder is applied and a result frame sent", async () => {
  const e = linked();
  e.sock().receive({ type: "command", id: "c1", kind: "create_actor", label: "Aldous", payload: { document: doc() } });
  await flushed();
  const res = e.sock().sent.find((f) => f.type === "result");
  assert.equal(res.id, "c1");
  assert.equal(res.ok, true);
  assert.equal(res.result.document_id, "A1");
  e.timers.filter((t) => t.live).at(-1).fn(); // the batch window
  await flushed();
  assert.equal(e.msgs.length, 1);
  assert.deepEqual(e.msgs[0].whisper, ["g1"]);
});

test("a routine reconnect whispers nothing; losing the holder for 5 minutes does", async () => {
  const e = linked();
  e.sock().drop(1006);
  e.timers.filter((t) => t.live && t.ms === 1000).at(-1).fn(); // reconnect backoff
  e.sock().open();
  e.sock().receive({ type: "holder" });
  await flushed();
  assert.equal(e.msgs.length, 0);
  e.sock().drop(1006);
  e.timers.filter((t) => t.live && t.ms === DOWN_AFTER_MS).at(-1).fn();
  await flushed();
  assert.equal(e.msgs.length, 1);
  assert.match(e.msgs[0].content, /^Down/);
});

test("close code 4401 whispers unpaired from the holder", async () => {
  const e = linked();
  e.sock().drop(4401);
  await flushed();
  assert.match(e.msgs[0].content, /^Unpaired/);
});

test("an event frame goes out only from the holder", () => {
  const h = linked();
  h.link.send(sceneEvent({ id: "s1", name: "Cellar" }, { active: true }));
  assert.equal(h.sock().sent.at(-1).name, "scene_activated");
});

test("the logger is never given a token or any payload content", async () => {
  const e = linked();
  e.sock().receive({ type: "command", id: "c1", kind: "create_actor", label: PAYLOAD_TEXT, payload: { document: doc({ name: PAYLOAD_TEXT, system: { note: PAYLOAD_TEXT } }) } });
  e.sock().receive({ type: "command", id: "c2", kind: "bogus", label: PAYLOAD_TEXT, payload: { note: PAYLOAD_TEXT } });
  e.sock().receive({ type: "command", id: "c3", kind: "create_actor", label: PAYLOAD_TEXT, payload: { document: doc({ img: `javascript:${PAYLOAD_TEXT}` }) } });
  await flushed();
  const dump = JSON.stringify(e.logs);
  assert.ok(!dump.includes(TOKEN));
  assert.ok(!dump.includes(PAYLOAD_TEXT));
  assert.ok(e.logs.length > 0);
});

test("create applies only allowlisted keys and our own flag scope", async () => {
  const w = world();
  await createApplier(w.deps).apply(create("c-allow", { document: doc({
    name: "Brenna", ownership: { default: 3 }, folder: "x", items: [{ name: "bad" }], sort: 5,
    flags: { other: { evil: true }, "quest-board": { link: "L-allow", command: "forged", extra: "x" } },
  }) }));
  assert.equal(w.creates.length, 1);
  const d = w.creates[0];
  for (const k of Object.keys(d)) assert.ok(["name", "type", "img", "system", "flags"].includes(k), `unexpected key ${k}`);
  assert.equal(d.type, "npc");
  assert.deepEqual(Object.keys(d.flags), ["quest-board"]);
  assert.equal(d.flags["quest-board"].command, "c-allow");
  assert.equal(d.flags["quest-board"].link, "L-allow");
  assert.equal(d.flags["quest-board"].extra, undefined);
});

test("a whisper says what was done, not always that something was added (#1776)", async () => {
  const cases = [
    [{ kind: "show_journal", ok: true, created: true }, ["Arrived"]],
    [{ kind: "show_journal", ok: true, created: false }, ["Updated"]],
    [{ kind: "update_actor", ok: true, created: true }, ["Arrived"]],
    [{ kind: "show_journal", ok: true, revoke: true, created: false }, ["TakenBack"]],
    [{ kind: "create_actor", ok: true, duplicate: true, created: false }, []],
    [{ kind: "create_actor", ok: false, error: "x" }, ["Failed"]],
    [{ kind: "update_journal", ok: false, error: "x" }, ["NotUpdated"]],
    [{ kind: "set_play", ok: false, error: "x" }, ["NotUpdated"]],
    [{ kind: "view_scene", ok: false, error: "x" }, ["NotShown"]],
    [{ kind: "show_journal", ok: false, revoke: true, error: "x" }, ["NotTakenBack"]],
  ];
  const strings = JSON.parse(readFileSync(new URL("../lang/en.json", import.meta.url), "utf8")).QUESTBOARD.Whisper;
  for (const [result, want] of cases) {
    const e = whisperEnv();
    e.w.result({ name: "The warrant", ...result });
    e.fire();
    await flushed();
    assert.deepEqual(e.msgs.map((m) => m.content.split("|")[0]), want, JSON.stringify(result));
    for (const key of want) assert.ok(strings[key], key);
  }
});
