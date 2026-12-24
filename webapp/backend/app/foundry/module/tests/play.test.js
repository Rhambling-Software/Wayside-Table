import { test } from "node:test";
import assert from "node:assert/strict";
import { createLink } from "../scripts/link.js";
import {
  createPlay, checkChatFields, plainText, BATCH_SIZE, BUFFER_MAX, SEND_INTERVAL_MS, STALE_AFTER_MS,
} from "../scripts/play.js";

const getProperty = (obj, path) => path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj);

const CHAT = [
  { key: "type", path: "flags.pf2e.context.type" },
  { key: "outcome", path: "flags.pf2e.context.outcome" },
  { key: "target", path: "flags.pf2e.context.target.actor" },
];

function setup({ canSend = true, names = { "Actor.t1": "the bandit" }, seen = { "Actor.t1": true }, unseen } = {}) {
  const env = {
    clock: 1_000_000, timers: [], sent: [], emitted: [], logs: [], canSend, ids: 0,
  };
  const deps = {
    now: () => env.clock,
    setTimeout: (fn, ms) => { const t = { fn, ms, live: true }; env.timers.push(t); return t; },
    clearTimeout: (t) => { if (t) t.live = false; },
    canSend: () => env.canSend,
    send: (f) => env.sent.push(f),
    emit: (p) => env.emitted.push(p),
    getProperty,
    nameOf: (uuid) => names[uuid] ?? null,
    nameSeen: (uuid) => seen[uuid] === true,
    unseenNames: unseen,
    userName: (id) => ({ u1: "Ryan", u2: "Brenna" }[id] ?? null),
    currentUser: () => ({ id: "u1", name: "Ryan", isGM: true }),
    isGM: (id) => id === "u1",
    randomId: () => `id${++env.ids}`,
    log: { debug: (...a) => env.logs.push(a) },
  };
  env.play = createPlay(deps);
  env.live = () => env.timers.filter((t) => t.live);
  // Fire the pending flush timer, moving the clock the way a real timer would.
  env.tick = () => {
    const t = env.live().at(-1);
    assert.ok(t, "a timer is pending");
    t.live = false;
    env.clock += t.ms;
    t.fn();
    return t.ms;
  };
  env.on = (chat = CHAT) => env.play.request({ type: "request", name: "events", chat });
  return env;
}

function message(over = {}) {
  return {
    id: "m1", timestamp: 999_000, flavor: "<b>Strike</b>", content: "<p>24</p>",
    speaker: { alias: "Mira" }, author: { id: "u2", name: "Brenna" },
    rolls: [{ formula: "1d20+5", total: 24, dice: [{ faces: 20, results: [{ result: 19, active: true }, { result: 3, active: false }] }] }],
    flags: { pf2e: { context: { type: "attack-roll", outcome: "success", target: { actor: "Actor.t1" } } } },
    ...over,
  };
}

// A message whose flags cannot be read.
function throwing() {
  const m = message();
  Object.defineProperty(m, "flags", { get() { throw new Error("SECRET"); } });
  return m;
}

const events = (env) => env.sent.flatMap((f) => f.data.events);

test("nothing is captured until the server asks, and not after it stops", () => {
  const env = setup();
  env.play.onChat(message());
  env.play.onCombatStart({ id: "c1", round: 1 }, {});
  assert.equal(env.play.buffered, 0);
  assert.equal(env.on(), true);
  assert.equal(env.play.enabled, true);
  env.play.onChat(message());
  assert.equal(env.play.buffered, 1);
  assert.equal(env.play.request({ name: "events_off" }), true);
  assert.equal(env.play.enabled, false);
  env.play.onChat(message({ id: "m2" }));
  assert.equal(env.play.buffered, 0);
  assert.equal(env.play.request({ name: "actors" }), false);
});

test("a chat message is read through the requested paths only", () => {
  const env = setup();
  env.on([{ key: "type", path: "flags.pf2e.context.type" }]);
  env.play.onChat(message());
  env.tick();
  const [e] = events(env);
  assert.deepEqual(e.values, { type: "attack-roll" }); // outcome and target were not asked for
  assert.equal(e.id, "chat:m1");
  assert.equal(e.kind_hint, "roll");
  assert.equal(e.audience, "public");
  assert.equal(e.actor, "Mira");
  assert.equal(e.user, "Brenna");
  assert.equal(e.flavor, "Strike");
  assert.equal(e.at, 1_000_000); // the holder's clock when it saw it, not the message's own timestamp
  assert.deepEqual(e.rolls, [{ formula: "1d20+5", total: 24, d20: [19] }]);
});

test("a UUID is sent as the name it points at, and never as itself", () => {
  const env = setup({ names: { "Actor.t1": "the bandit" } });
  env.on();
  env.play.onChat(message());
  env.play.onChat(message({
    id: "m2", flags: { pf2e: { context: { type: "attack-roll", target: { actor: "Actor.nobody" } } } },
  }));
  env.tick();
  const [a, b] = events(env);
  assert.equal(a.values.target, "the bandit");
  assert.ok(!("target" in b.values));
  assert.ok(!JSON.stringify(env.sent).includes("Actor."));
});

test("paths that fail the shape check refuse the whole request", () => {
  for (const bad of [
    [{ key: "a", path: "a b" }], [{ key: "a", path: "x()" }], [{ key: "1a", path: "a" }],
    [{ key: "a" }], "x", Array.from({ length: 21 }, (_, i) => ({ key: `k${i}`, path: "a" })),
  ]) {
    const env = setup();
    env.play.request({ name: "events", chat: bad });
    assert.equal(env.play.enabled, false);
  }
  assert.deepEqual(checkChatFields([]), []);
  assert.equal(checkChatFields(null), null);
  const env = setup();
  env.play.request({ name: "events" }); // a system with no adapter
  assert.equal(env.play.enabled, true);
});

test("a throwing path or a throwing message costs nothing else", () => {
  const env = setup();
  env.on();
  env.play.onChat(throwing());
  env.play.onChat(null);
  env.play.onChat({ id: 5 });
  env.play.onChat(message({ id: "m3" }));
  assert.equal(env.play.buffered, 1);
});

test("whispers and blind rolls are GM-only; our own notices are not play", () => {
  const env = setup();
  env.on();
  env.play.onChat(message({ id: "w", whisper: ["u1"] }));
  env.play.onChat(message({ id: "b", blind: true }));
  env.play.onChat(message({ id: "n", flags: { "quest-board": { notice: true } } }));
  env.play.onChat(message({ id: "p", whisper: [] }));
  env.tick();
  const got = Object.fromEntries(events(env).map((e) => [e.id, e.audience]));
  assert.deepEqual(got, { "chat:w": "gm", "chat:b": "gm", "chat:p": "public" });
});

test("typed chat is plain text; an empty message is nothing", () => {
  const env = setup();
  env.on();
  env.play.onChat(message({
    id: "t", rolls: [], flavor: "", content: `<p>Hello <b>all</b></p>${"x".repeat(400)}`, flags: {},
  }));
  env.play.onChat(message({ id: "e", rolls: [], flavor: "", content: "<p> </p>", flags: {} }));
  env.tick();
  const [t, ...rest] = events(env);
  assert.equal(rest.length, 0);
  assert.equal(t.kind_hint, "chat");
  assert.ok(t.text.startsWith("Hello all"));
  assert.equal(t.text.length, 300);
  assert.equal(plainText(5), "");
});

test("combat: start, round, turn and end", () => {
  const env = setup();
  env.on();
  env.play.onCombatStart({ id: "c1", round: 1 }, { round: 1, turn: 0 });
  env.play.onCombatUpdate({ id: "c1", round: 1, turn: 1 }, { turn: 1, _id: "c1" });
  env.play.onCombatUpdate({ id: "c1", round: 2, turn: 0, combatant: { name: "Skell" } }, { round: 2, turn: 0 });
  env.play.onCombatUpdate({ id: "c1", round: 2, turn: 0 }, { scale: 3 }); // nothing about turns
  env.play.onCombatUpdate({ id: "c1", round: 0, turn: 0 }, { turn: 0 }); // not started
  env.play.onCombatDelete({ id: "c1", round: 2 });
  env.tick();
  assert.deepEqual(
    events(env).map((e) => [e.id, e.kind_hint, e.round, e.turn, e.actor]),
    [
      ["combat:c1:start", "combat_start", 1, undefined, undefined],
      ["combat:c1:r1t1", "turn", 1, 1, undefined],
      ["combat:c1:r2", "round", 2, undefined, undefined],
      ["combat:c1:r2t0", "turn", 2, 0, "Skell"],
      ["combat:c1:end", "combat_end", 2, undefined, undefined],
    ],
  );
});

test("batches go at most once a second, 20 to a frame", () => {
  const env = setup();
  env.on();
  for (let i = 0; i < 45; i += 1) env.play.onChat(message({ id: `m${i}` }));
  assert.equal(env.sent.length, 0);
  assert.equal(env.live().length, 1); // one timer, not one per event
  env.tick();
  assert.equal(env.sent.length, 1);
  assert.equal(env.sent[0].data.events.length, BATCH_SIZE);
  assert.equal(env.sent[0].type, "event");
  assert.equal(env.sent[0].name, "play");
  assert.equal(env.live().at(-1).ms, SEND_INTERVAL_MS); // the next waits out the second
  env.tick();
  assert.equal(env.sent[1].data.events.length, 20);
  env.tick();
  assert.equal(env.sent[2].data.events.length, 5);
  assert.equal(env.live().length, 0);
  // A lone event after a quiet spell goes at once.
  env.clock += 5000;
  env.play.onChat(message({ id: "late" }));
  assert.equal(env.live().at(-1).ms, 0);
});

test("the buffer holds 200 while disconnected and drops the oldest", () => {
  const env = setup({ canSend: false });
  env.on();
  for (let i = 0; i < 230; i += 1) env.play.onChat(message({ id: `m${i}` }));
  assert.equal(env.play.buffered, BUFFER_MAX);
  assert.equal(env.sent.length, 0);
  assert.equal(env.live().length, 0); // nothing to wait for while it cannot send
  // The socket is back and the server asks again: the newest 200 go out.
  env.canSend = true;
  env.on();
  while (env.live().length) env.tick();
  const ids = events(env).map((e) => e.id);
  assert.equal(ids.length, 200);
  assert.equal(ids[0], "chat:m30");
  assert.equal(ids.at(-1), "chat:m229");
});

test("the offset comes from the ping and rides on every frame", () => {
  const env = setup();
  env.on();
  env.play.onChat(message({ id: "a" }));
  env.tick();
  assert.ok(!("offset_ms" in env.sent[0].data)); // none measured yet
  env.play.onPing(env.clock + 250);
  assert.equal(env.play.offset, 250);
  env.play.onPing("x");
  env.play.onPing(undefined);
  assert.equal(env.play.offset, 250);
  env.play.onChat(message({ id: "b" }));
  env.tick();
  assert.equal(env.sent[1].data.offset_ms, 250);
});

test("events_off sends what is waiting and forgets the rest", () => {
  const env = setup();
  env.on();
  for (let i = 0; i < 25; i += 1) env.play.onChat(message({ id: `m${i}` }));
  env.play.request({ name: "events_off" });
  assert.deepEqual(env.sent.map((f) => f.data.events.length), [20, 5]);
  assert.equal(env.play.buffered, 0);
  assert.equal(env.live().length, 0);
});

test("a buffer nobody asks about after reconnecting is thrown away", () => {
  const env = setup({ canSend: false });
  env.on();
  env.play.onChat(message());
  env.play.onLost();
  env.canSend = true;
  env.play.onHolder(true);
  assert.equal(env.play.enabled, false); // waits for the server's word
  assert.equal(env.play.buffered, 1);
  const stale = env.live().at(-1);
  assert.equal(stale.ms, STALE_AFTER_MS);
  stale.fn();
  assert.equal(env.play.buffered, 0);
});

test("a buffer the server does ask about is sent", () => {
  const env = setup({ canSend: false });
  env.on();
  env.play.onChat(message());
  env.play.onLost();
  env.canSend = true;
  env.play.onHolder(true);
  env.on();
  env.live().forEach((t) => { if (t.ms === STALE_AFTER_MS) t.live = false; });
  env.tick();
  assert.equal(events(env).length, 1);
});

test("a standby frame or stopping ends capture and forgets the buffer", () => {
  for (const end of [(p) => p.onHolder(false), (p) => p.onStopped()]) {
    const env = setup();
    env.on();
    env.play.onChat(message());
    end(env.play);
    assert.equal(env.play.enabled, false);
    assert.equal(env.play.buffered, 0);
  }
});

test("a bookmark on the holder is an event", () => {
  const env = setup();
  env.on();
  assert.equal(env.play.bookmark("The vault <b>opens</b>"), true);
  env.clock += 5000;
  assert.equal(env.play.bookmark(), true);
  env.clock += 5000;
  assert.equal(env.play.bookmark("x".repeat(500)), true);
  env.tick();
  const [a, b, c] = events(env);
  assert.deepEqual(
    { id: a.id, kind: a.kind_hint, text: a.text, user: a.user, audience: a.audience },
    { id: "bookmark:id1", kind: "bookmark", text: "The vault opens", user: "Ryan", audience: "public" },
  );
  assert.equal(b.text, "");
  assert.equal(c.text.length, 100);
  // Only the capture hint went out on the channel, never a bookmark.
  assert.deepEqual(env.emitted, [{ type: "capture", on: true }]);
});

test("a bookmark from anyone else goes to the holder over the socket channel", () => {
  const player = setup();
  player.play.onSocket({ type: "capture", on: true }, "u1");
  assert.equal(player.play.bookmark("Look at this"), true);
  assert.deepEqual(player.emitted, [{ type: "bookmark", label: "Look at this" }]);
  assert.equal(player.sent.length, 0);

  const holder = setup();
  holder.on();
  holder.play.onSocket({ type: "bookmark", label: "Look at this" }, "u2");
  holder.tick();
  const [e] = events(holder);
  // The user is who the world says sent it, not what the payload claims.
  assert.deepEqual([e.kind_hint, e.text, e.user], ["bookmark", "Look at this", "Brenna"]);
  holder.play.onSocket({ type: "bookmark", label: "x", user: "Ryan" }, "ghost");
  holder.play.onSocket({ type: "other" }, "u2");
  holder.play.onSocket(null, "u2");
  assert.equal(holder.play.buffered, 0);
});

test("a socket bookmark is ignored when this browser is not capturing", () => {
  const env = setup();
  env.play.onSocket({ type: "bookmark", label: "x" }, "u2");
  assert.equal(env.play.buffered, 0);
});

test("nothing is logged with a name, a roll or a line of chat", () => {
  const env = setup();
  env.on([{ key: "a", path: "a b" }]);
  env.on();
  env.play.onChat(throwing());
  assert.ok(!JSON.stringify(env.logs).match(/SECRET|Mira|Brenna|24/));
});

// ---- through the link: the request, the ping and the frame it sends ----

class FakeSocket {
  static instances = [];
  constructor(url) { this.url = url; this.readyState = 0; this.sent = []; FakeSocket.instances.push(this); }
  send(data) { this.sent.push(JSON.parse(data)); }
  close() { this.readyState = 3; }
  open() { this.readyState = 1; this.onopen?.(); }
  receive(frame) { this.onmessage?.({ data: JSON.stringify(frame) }); }
}

test("through the link: holder, events, a ping with the clock, a batch", () => {
  FakeSocket.instances = [];
  const env = setup();
  let link;
  link = createLink({
    WebSocket: FakeSocket, setTimeout: () => ({}), clearTimeout() {}, now: () => env.clock,
    url: "wss://qb.example/api/foundry/ws", moduleVersion: "5.0.0",
    isGM: () => true, role: () => 4,
    identity: () => ({ world: { id: "w1" }, user: { id: "u1", name: "Ryan", role: 4 } }),
    getToken: () => "tok", setToken() {}, setCampaign() {}, onChange() {},
    log: { debug() {} },
    onRequest: (f) => env.play.request(f),
    onPing: (t) => env.play.onPing(t),
    onHolder: (h) => env.play.onHolder(h),
  });
  const send = (f) => link.send(f);
  const play = createPlay({ ...{
    now: () => env.clock, setTimeout: (fn, ms) => { const t = { fn, ms }; env.piped = t; return t; },
    clearTimeout() {}, canSend: () => link.isHolder, send, emit() {}, getProperty,
    nameOf: () => null, userName: () => null, currentUser: () => ({ id: "u1", name: "Ryan" }),
    randomId: () => "r1", log: { debug() {} },
  } });
  env.play = play;
  link.start();
  const sock = FakeSocket.instances.at(-1);
  sock.open();
  sock.receive({ type: "holder" });
  sock.receive({ type: "request", name: "events", chat: CHAT });
  assert.equal(play.enabled, true);
  sock.receive({ type: "ping", t: env.clock + 40 });
  assert.equal(play.offset, 40);
  assert.ok(sock.sent.some((f) => f.type === "pong"));
  play.onChat(message());
  env.piped.fn();
  const frame = sock.sent.at(-1);
  assert.equal(frame.name, "play");
  assert.equal(frame.data.offset_ms, 40);
  assert.equal(frame.data.events[0].id, "chat:m1");
  // A standby frame ends it.
  sock.receive({ type: "standby", held_by: "Other" });
  assert.equal(play.enabled, false);
});

// ---- bookmark limits ----

test("one bookmark per sender every 5 seconds; extras are dropped silently", () => {
  const env = setup();
  env.on();
  env.play.onSocket({ type: "bookmark", label: "a" }, "u2");
  env.play.onSocket({ type: "bookmark", label: "b" }, "u2");
  env.clock += 4999;
  env.play.onSocket({ type: "bookmark", label: "c" }, "u2");
  assert.equal(env.play.buffered, 1);
  // Another sender is not held back by u2.
  env.play.onSocket({ type: "bookmark", label: "d" }, "u1");
  assert.equal(env.play.buffered, 2);
  env.clock += 5000;
  env.play.onSocket({ type: "bookmark", label: "e" }, "u2");
  assert.equal(env.play.buffered, 3);
});

test("the holder's own bookmark follows the same limit", () => {
  const env = setup();
  env.on();
  assert.equal(env.play.bookmark("one"), true);
  assert.equal(env.play.bookmark("two"), false);
  assert.equal(env.play.buffered, 1);
  assert.deepEqual(env.emitted, [{ type: "capture", on: true }]); // dropped, not handed on
  env.clock += 5000;
  assert.equal(env.play.bookmark("three"), true);
});

test("at most 20 bookmarks wait in the buffer, and real events are never evicted for them", () => {
  const env = setup({ canSend: false });
  env.on();
  for (let i = 0; i < 40; i += 1) {
    env.clock += 5000;
    env.play.onSocket({ type: "bookmark", label: `m${i}` }, "u2");
  }
  assert.equal(env.play.buffered, 20);
  for (let i = 0; i < 180; i += 1) env.play.onChat(message({ id: `m${i}` }));
  assert.equal(env.play.buffered, 200);
  env.clock += 5000;
  env.play.onSocket({ type: "bookmark", label: "late" }, "u2"); // full: dropped
  assert.equal(env.play.buffered, 200);
  env.canSend = true;
  env.on();
  while (env.live().length) env.tick();
  const all = events(env);
  assert.equal(all.filter((e) => e.kind_hint === "bookmark").length, 20);
  assert.equal(all.filter((e) => e.kind_hint === "roll").length, 180);
});

test("each bookmark says whether a GM made it, from the world and not the payload", () => {
  const env = setup();
  env.on();
  env.play.bookmark("mine");
  env.play.onSocket({ type: "bookmark", label: "x", by_gm: true }, "u2");
  env.tick();
  const [a, b] = events(env);
  assert.equal(a.by_gm, true);
  assert.equal(b.by_gm, false);
});

const TARGET = [{ key: "target", path: "flags.pf2e.context.target.actor" }];

test("a target name the players can't see is flagged hidden, and the event stays public (D366)", () => {
  const env = setup({ names: { "Actor.t1": "Doppelganger (the mayor)" }, seen: {} });
  env.on(TARGET);
  env.play.onChat(message());
  env.tick();
  const [e] = events(env);
  assert.equal(e.values.target, "Doppelganger (the mayor)");
  assert.deepEqual(e.hidden_names, ["target"]);
  assert.equal(e.audience, "public");
});

test("a visible target leaves a public roll public with nothing hidden", () => {
  const env = setup();
  env.on(TARGET);
  env.play.onChat(message());
  env.tick();
  assert.equal(events(env)[0].audience, "public");
  assert.equal("hidden_names" in events(env)[0], false);
});

test("a target that is the speaking actor is dropped: it neither names nor hides the event", () => {
  // An actor with no token makes nameSeen false; as the roller it must not count.
  const env = setup({ names: { "Actor.abc": "Mira" }, seen: { "Actor.abc": true, "Scene.sc.Token.tk": true } });
  env.on(TARGET);
  env.play.onChat(message({
    speaker: { alias: "Mira", actor: "abc" },
    flags: { pf2e: { context: { type: "saving-throw", target: { actor: "Actor.abc" } } } },
  }));
  env.play.onChat(message({
    id: "m2", speaker: { alias: "Mira", actor: "abc", token: "tk", scene: "sc" },
    flags: { pf2e: { context: { type: "saving-throw", target: { actor: "Scene.sc.Token.tk.Actor.abc" } } } },
  }));
  env.tick();
  for (const e of events(env)) {
    assert.equal("target" in e.values, false);
    assert.equal("hidden_names" in e, false);
    assert.equal(e.audience, "public");
  }
});

test("another token of the speaker's actor is a real target", () => {
  const env = setup({ names: { "Scene.sc.Token.t2.Actor.abc": "Goblin B" }, seen: { "Scene.sc.Token.t2.Actor.abc": true, "Scene.sc.Token.t1": true } });
  env.on(TARGET);
  env.play.onChat(message({
    speaker: { alias: "Goblin A", actor: "abc", token: "t1", scene: "sc" },
    flags: { pf2e: { context: { type: "attack-roll", target: { actor: "Scene.sc.Token.t2.Actor.abc" } } } },
  }));
  env.tick();
  assert.equal(events(env)[0].values.target, "Goblin B");
});

test("a speaker whose token the players can't see is hidden by name, the event stays public", () => {
  const env = setup({ seen: { "Actor.t1": true } });
  env.on(TARGET);
  env.play.onChat(message({ speaker: { alias: "Goblin", actor: "g1", token: "tk", scene: "sc" } }));
  env.tick();
  const [e] = events(env);
  assert.equal(e.actor, "Goblin");
  assert.deepEqual(e.hidden_names, ["actor"]);
  assert.equal(e.audience, "public");
});

test("a visible speaker with a hidden target, then both hidden", () => {
  const env = setup({ names: { "Actor.t1": "Shade" }, seen: { "Scene.sc.Token.tk": true } });
  env.on(TARGET);
  env.play.onChat(message({ speaker: { alias: "Mira", actor: "m1", token: "tk", scene: "sc" } }));
  env.play.onChat(message({ id: "m2", speaker: { alias: "Goblin", actor: "g1", token: "tk2", scene: "sc" } }));
  env.tick();
  const [a, b] = events(env);
  assert.deepEqual(a.hidden_names, ["target"]);
  assert.deepEqual(b.hidden_names, ["actor", "target"]);
});

test("a speaker with no token is judged by its actor", () => {
  const env = setup({ seen: { "Actor.g1": true, "Actor.t1": true } });
  env.on(TARGET);
  env.play.onChat(message({ speaker: { alias: "Goblin", actor: "g1" } }));
  env.play.onChat(message({ id: "m2", speaker: { alias: "Ogre", actor: "o1" } }));
  env.tick();
  const [a, b] = events(env);
  assert.equal("hidden_names" in a, false);
  assert.deepEqual(b.hidden_names, ["actor"]);
});

test("a whisper stays GM-only whatever the names", () => {
  const env = setup();
  env.on(TARGET);
  env.play.onChat(message({ whisper: ["u1"] }));
  env.tick();
  assert.equal(events(env)[0].audience, "gm");
});

test("a hidden combatant's turn is GM-only; a visible token with a name the players can't see is public with the name flagged", () => {
  const env = setup();
  env.on();
  env.play.onCombatUpdate({ id: "c1", round: 1, turn: 0, combatant: { name: "Skell" } }, { turn: 0 });
  env.play.onCombatUpdate({ id: "c1", round: 1, turn: 1, combatant: { name: "The mayor", hidden: true } }, { turn: 1 });
  env.play.onCombatUpdate({ id: "c1", round: 1, turn: 2, combatant: { name: "Shade", token: { playersCanSeeName: false } } }, { turn: 2 });
  env.play.onCombatUpdate({ id: "c1", round: 1, turn: 3, combatant: { name: "Wraith", hidden: true, token: { playersCanSeeName: false } } }, { turn: 3 });
  env.tick();
  assert.deepEqual(
    events(env).map((e) => [e.actor, e.audience, e.hidden_names]),
    [["Skell", "public", undefined], ["The mayor", "gm", undefined], ["Shade", "public", ["actor"]], ["Wraith", "gm", ["actor"]]],
  );
});

// ---- the capture hint for the button (D361) ----


test("the holder tells the other clients when capture starts and stops", () => {
  const env = setup();
  env.on();
  env.on(); // a second request while on says nothing new
  env.play.request({ type: "request", name: "events_off" });
  env.play.onHolder(false); // already off
  assert.deepEqual(env.emitted, [{ type: "capture", on: true }, { type: "capture", on: false }]);
});

test("a holder that loses the link says capture is off", () => {
  const env = setup();
  env.on();
  env.play.onStopped();
  assert.deepEqual(env.emitted.at(-1), { type: "capture", on: false });
});

test("another client learns the state from the channel and tells the UI once", () => {
  const seen = [];
  const env = setup();
  const play = createPlay({
    now: () => 0, setTimeout: () => ({}), clearTimeout: () => {}, canSend: () => false, send() {},
    emit: (p) => env.emitted.push(p), getProperty, nameOf: () => null, nameSeen: () => false,
    userName: () => null, currentUser: () => ({ id: "u2", name: "Brenna", isGM: false }),
    isGM: (id) => id === "u1", randomId: () => "x", onCapture: (on) => seen.push(on), log: { debug() {} },
  });
  assert.equal(play.capturing, false);
  play.onSocket({ type: "capture", on: true }, "u1");
  play.onSocket({ type: "capture", on: true }, "u1");
  assert.equal(play.capturing, true);
  play.onSocket({ type: "capture", on: "yes" }, "u1");
  play.onSocket({ type: "capture", on: false }, "u1");
  assert.equal(play.capturing, false);
  assert.deepEqual(seen, [true, false]);
  play.ask();
  assert.deepEqual(env.emitted.at(-1), { type: "capture?" });
  // Nobody is capturing, so there is nobody to hand a bookmark to.
  assert.equal(play.bookmark("here"), false);
  assert.deepEqual(env.emitted.at(-1), { type: "capture?" });
  // A hint is not a bookmark: this client still only hands bookmarks on.
  play.onSocket({ type: "capture", on: true }, "u1");
  assert.equal(play.bookmark("here"), true);
  assert.deepEqual(env.emitted.at(-1), { type: "bookmark", label: "here" });
});

test("the holder answers a question with its state, and a hint never overrides it", () => {
  const env = setup();
  env.play.onSocket({ type: "capture?" }, "u2");
  assert.equal(env.emitted.length, 0); // not capturing: nothing to say
  env.on();
  env.emitted.length = 0;
  env.play.onSocket({ type: "capture?" }, "u2");
  assert.deepEqual(env.emitted, [{ type: "capture", on: true }]);
  env.play.onSocket({ type: "capture", on: false }, "u2");
  assert.equal(env.play.capturing, true);
});

test("a player's press while the holder captures is recorded under the player", () => {
  const holder = setup();
  holder.on();
  holder.play.onSocket({ type: "bookmark", label: "Now" }, "u2");
  holder.clock += 5000;
  holder.play.onSocket({ type: "bookmark", label: "Again" }, "u2");
  holder.tick();
  const list = events(holder);
  assert.deepEqual(list.map((e) => [e.text, e.user, e.by_gm]), [["Now", "Brenna", false], ["Again", "Brenna", false]]);
});

test("a chat event carries the speaking actor's plain id, and never a UUID", () => {
  const env = setup();
  env.on();
  env.play.onChat(message({ id: "a1", speaker: { alias: "Mira", actor: "abc123XYZ" } }));
  env.play.onChat(message({ id: "a2", speaker: { alias: "Mira", actor: "Actor.abc123" } }));
  env.play.onChat(message({ id: "a3", speaker: { alias: "Mira" } }));
  env.tick();
  assert.deepEqual(events(env).map((e) => e.actor_id), ["abc123XYZ", undefined, undefined]);
});

test("a chat event carries its author's id and a whisper's recipients, as plain ids only", () => {
  const env = setup();
  env.on();
  env.play.onChat(message({ id: "w", author: { id: "u2", name: "Brenna" }, whisper: ["u1", "Actor.x", "u1", "u3"] }));
  env.play.onChat(message({ id: "b", author: { id: "u2" }, blind: true, whisper: ["u1"] }));
  env.play.onChat(message({ id: "p", author: "u2", whisper: [] }));
  env.play.onChat(message({ id: "x", author: { id: "../u2" } }));
  env.tick();
  const got = Object.fromEntries(events(env).map((e) => [e.id, [e.author_id, e.whisper_ids]]));
  assert.deepEqual(got, {
    "chat:w": ["u2", ["u1", "u3"]],
    "chat:b": ["u2", undefined],
    "chat:p": ["u2", undefined],
    "chat:x": [undefined, undefined],
  });
});

test("a hidden creature's name in typed chat or a flavor is sent as a hidden word", () => {
  const env = setup({ unseen: () => ["Vex", "Goblin Boss", "Ash"] });
  env.on();
  env.play.onChat(message({ id: "t1", rolls: [], flags: {}, content: "<p>Watch out, vex is behind you</p>", flavor: "" }));
  env.play.onChat(message({ id: "t2", flavor: "Strike vs Goblin Boss", flags: {} }));
  env.play.onChat(message({ id: "t3", rolls: [], flags: {}, content: "<p>Ashes everywhere</p>", flavor: "" }));
  env.tick();
  const [a, b, c] = events(env);
  assert.deepEqual(a.hidden_words, ["Vex"]);
  assert.deepEqual(b.hidden_words, ["Goblin Boss"]);
  assert.equal("hidden_words" in c, false);
});

test("an unseen-names failure sends the line without hidden words", () => {
  const env = setup({ unseen: () => { throw new Error("SECRET"); } });
  env.on();
  env.play.onChat(message({ rolls: [], flags: {}, content: "<p>Vex</p>", flavor: "" }));
  env.tick();
  const [e] = events(env);
  assert.equal(e.text, "Vex");
  assert.equal("hidden_words" in e, false);
});

// ---- the button while the link changes hands, and what a press says (#1773) ----

/** A player's browser, which only listens and hands bookmarks on. */
function listener({ gmPresent = () => true } = {}) {
  const me = { clock: 0, emitted: [], seen: [] };
  me.play = createPlay({
    now: () => me.clock, setTimeout: () => ({}), clearTimeout() {}, canSend: () => false, send() {},
    emit: (p) => me.emitted.push(p), getProperty, nameOf: () => null, nameSeen: () => false,
    userName: () => null, currentUser: () => ({ id: "u2", name: "Brenna", isGM: false }),
    isGM: (id) => id !== "u2" && id !== "u4", gmPresent, randomId: () => "x",
    onCapture: (on) => me.seen.push(on), log: { debug() {} },
  });
  return me;
}

/** Deliver what one browser sent to another, as the user *from*. */
const deliver = (env, play, from) => env.emitted.splice(0).forEach((p) => play.onSocket(p, from));

test("an old holder coming back on standby leaves the players' button on, and learns the state", () => {
  const a = setup();
  const b = setup();
  const player = listener();
  a.play.onHolder(true);
  a.on();
  deliver(a, player.play, "u1");
  a.play.onLost();
  b.play.onHolder(true);
  b.on();
  deliver(b, player.play, "u3");
  a.play.onHolder(false);
  assert.deepEqual(a.emitted, [{ type: "capture?" }]);
  assert.equal(a.play.capturing, false);
  a.emitted.forEach((p) => { player.play.onSocket(p, "u1"); b.play.onSocket(p, "u1"); });
  assert.deepEqual(player.seen, [true]);
  deliver(b, a.play, "u1");
  assert.equal(a.play.capturing, true);
});

test("a new holder that isn't asked to capture tells the others it is off", () => {
  for (const settle of [
    (env) => env.play.request({ type: "request", name: "events_off" }),
    (env) => assert.equal(env.tick(), STALE_AFTER_MS),
  ]) {
    const b = setup();
    b.play.onSocket({ type: "capture", on: true }, "u1"); // what the last holder said
    b.play.onHolder(true);
    assert.deepEqual(b.emitted, []);
    assert.equal(b.play.bookmark("too early"), false);
    b.play.onSocket({ type: "capture", on: false }, "u1"); // the last holder, late
    assert.equal(b.play.capturing, true); // its own word is what counts now
    settle(b);
    assert.deepEqual(b.emitted, [{ type: "capture", on: false }]);
    assert.equal(b.play.capturing, false);
  }
});

test("a browser that took over capture shows it off when it stops", () => {
  const b = setup();
  b.play.onSocket({ type: "capture", on: true }, "u1");
  b.play.onHolder(true);
  b.on();
  b.play.request({ type: "request", name: "events_off" });
  assert.equal(b.play.capturing, false);
});

test("only a GM's browser can say whether capture is on", () => {
  const player = listener();
  player.play.onSocket({ type: "capture", on: true }, "u4");
  assert.equal(player.play.capturing, false);
  player.play.onSocket({ type: "capture", on: true }, "u1");
  player.play.onSocket({ type: "capture", on: false }, "u4");
  assert.equal(player.play.capturing, true);
});

test("a player's press says no when it comes too soon or no GM is there to keep it", () => {
  let gm = true;
  const player = listener({ gmPresent: () => gm });
  player.play.onSocket({ type: "capture", on: true }, "u1");
  assert.equal(player.play.bookmark(), true);
  assert.equal(player.play.bookmark(), false);
  assert.equal(player.emitted.length, 1);
  player.clock += 5000;
  gm = false;
  assert.equal(player.play.bookmark(), false);
  assert.equal(player.emitted.length, 1);
  gm = true;
  assert.equal(player.play.bookmark(), true);
});
