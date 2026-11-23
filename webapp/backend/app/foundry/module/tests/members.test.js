import { test } from "node:test";
import assert from "node:assert/strict";
import { createLink } from "../scripts/link.js";
import {
  createMembers, checkFields, cleanValue, PATH_RE, MAX_ACTORS, MAX_FRAME_BYTES,
} from "../scripts/members.js";

class FakeSocket {
  static instances = [];
  constructor(url) { this.url = url; this.readyState = 0; this.sent = []; FakeSocket.instances.push(this); }
  send(data) { this.sent.push(JSON.parse(data)); }
  close() { this.readyState = 3; }
  open() { this.readyState = 1; this.onopen?.(); }
  receive(frame) { this.onmessage?.({ data: JSON.stringify(frame) }); }
}

const FIELDS = [
  { key: "level", path: "system.details.level.value" },
  { key: "class", path: "class.name" },
];
const REQUEST = { type: "request", name: "actors", fields: FIELDS };

const users = [
  { id: "gm1", name: "Ryan", isGM: true },
  { id: "p1", name: "Brenna", isGM: false },
  { id: "p2", name: "Skell", isGM: false },
];

const getProperty = (obj, path) => path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj);

function actor(id, over = {}) {
  return {
    id, name: `Actor ${id}`, type: "character",
    ownership: { default: 0, gm1: 3, p1: 3 },
    system: { details: { level: { value: 8 } } },
    class: { name: "Investigator" },
    ...over,
  };
}

function members(list, logs = []) {
  return createMembers({
    actors: () => list, users: () => users, getProperty, log: { debug: (...a) => logs.push(a) },
  });
}

test("the path check accepts dotted names and rejects anything else", () => {
  for (const ok of ["a", "system.details.level.value", "class.name", "a_b.c1"]) assert.ok(PATH_RE.test(ok), ok);
  for (const bad of ["", "1a", ".a", "a b", "a[0]", "a;b", "a()", "a-b", "x".repeat(101), "a\nb", "constructor.constructor('x')()"]) {
    assert.ok(!PATH_RE.test(bad), JSON.stringify(bad));
  }
});

test("a request with one bad path is refused whole, and nothing is read", () => {
  let reads = 0;
  const m = createMembers({
    actors: () => [actor("A1")], users: () => users,
    getProperty: () => { reads += 1; return 1; }, log: { debug() {} },
  });
  assert.equal(m.answer({ ...REQUEST, fields: [...FIELDS, { key: "x", path: "a b" }] }), null);
  assert.equal(reads, 0);
  assert.equal(checkFields([]), null);
  assert.equal(checkFields("nope"), null);
  assert.equal(checkFields(Array.from({ length: 21 }, (_, i) => ({ key: `k${i}`, path: `p${i}` }))), null);
  assert.ok(checkFields(Array.from({ length: 20 }, (_, i) => ({ key: `k${i}`, path: `p${i}` }))));
});

test("only a request named actors is answered", () => {
  assert.equal(members([actor("A1")]).answer({ ...REQUEST, name: "other" }), null);
});

test("only characters with a player owner are sent, with owner names and their plain ids", () => {
  const list = [
    actor("A1"),
    actor("A2", { type: "npc" }),
    actor("A3", { ownership: { default: 0, gm1: 3 } }), // GM only
    actor("A4", { ownership: { default: 3 } }), // everyone: no named player owner
    actor("A5", { ownership: { default: 0, p1: 3, p2: 3, gm1: 3 } }),
    actor("A6", { ownership: { default: 0, p2: 2 } }), // observer, not owner
  ];
  const frame = members(list).answer(REQUEST);
  assert.equal(frame.type, "event");
  assert.equal(frame.name, "actors");
  assert.deepEqual(frame.data.actors.map((a) => a.id), ["A1", "A5"]);
  assert.deepEqual(frame.data.actors[0].owners, ["Brenna"]);
  assert.deepEqual(frame.data.actors[1].owners, ["Brenna", "Skell"]);
  assert.deepEqual(frame.data.actors[0].owner_ids, ["p1"]);
  assert.deepEqual(frame.data.actors[1].owner_ids, ["p1", "p2"]);
  // The GM's id is never an owner id.
  assert.ok(!JSON.stringify(frame.data.actors).includes("gm1"));
});

test("the world's users go with the snapshot: id, name, isGM, nothing else", () => {
  const list = [
    { id: "gm1", name: "Ryan", isGM: true, role: 4, color: "#fff", avatar: "x.png", active: true },
    { id: "p1", name: "B".repeat(150), isGM: false },
    { id: "bad id!", name: "Nope", isGM: false },
    { id: "p3", name: "  ", isGM: false },
    { id: "p4", name: "Skell" },
  ];
  const m = createMembers({
    actors: () => [actor("A1")], users: () => list, getProperty, log: { debug() {} },
  });
  const frame = m.answer(REQUEST);
  assert.deepEqual(frame.data.users, [
    { id: "gm1", name: "Ryan", isGM: true },
    { id: "p1", name: "B".repeat(100), isGM: false },
    { id: "p4", name: "Skell", isGM: false },
  ]);
  assert.ok(!JSON.stringify(frame).includes("avatar"));
});

test("at most 50 users are sent, and a world with no player characters still sends them", () => {
  const many = Array.from({ length: 80 }, (_, i) => ({ id: `u${i}`, name: `n${i}`, isGM: false }));
  const m = createMembers({ actors: () => [], users: () => many, getProperty, log: { debug() {} } });
  const frame = m.answer(REQUEST);
  assert.equal(frame.data.users.length, 50);
  assert.deepEqual(frame.data.actors, []);
});

test("values keep strings, finite numbers, booleans and null; the rest is dropped", () => {
  assert.deepEqual(cleanValue("x".repeat(300)).value.length, 200);
  assert.deepEqual(cleanValue(7), { keep: true, value: 7 });
  assert.deepEqual(cleanValue(true), { keep: true, value: true });
  assert.deepEqual(cleanValue(null), { keep: true, value: null });
  for (const bad of [NaN, Infinity, -Infinity, {}, [], () => 1, undefined, 10n]) {
    assert.equal(cleanValue(bad).keep, false);
  }
  const a = actor("A1", { class: { name: { nested: 1 } } });
  const frame = members([a]).answer(REQUEST);
  assert.deepEqual(frame.data.actors[0].values, { level: 8 });
});

test("a value that throws, or is missing, is left out", () => {
  const m = createMembers({
    actors: () => [actor("A1")], users: () => users,
    getProperty: (_d, path) => { if (path === "class.name") throw new Error("boom"); return undefined; },
    log: { debug() {} },
  });
  assert.deepEqual(m.answer(REQUEST).data.actors[0].values, {});
});

test("an actor's portrait is sent when it is a short string, and left out otherwise (#1428)", () => {
  const list = [
    actor("A1", { img: "worlds/w/portrait.webp" }),
    actor("A2", { img: "x".repeat(301) }),
    actor("A3", { img: 5 }),
    actor("A4"),
  ];
  const sent = members(list).answer(REQUEST).data.actors;
  assert.equal(sent[0].img, "worlds/w/portrait.webp");
  assert.ok(!("img" in sent[1]) && !("img" in sent[2]) && !("img" in sent[3]));
});

test("at most 50 actors are sent", () => {
  const list = Array.from({ length: 80 }, (_, i) => actor(`A${i}`));
  assert.equal(members(list).answer(REQUEST).data.actors.length, MAX_ACTORS);
});

test("the frame stays under the transport cap by dropping actors", () => {
  const big = "y".repeat(200);
  const list = Array.from({ length: 50 }, (_, i) => actor(`A${i}`, {
    name: "n".repeat(200),
    ownership: Object.fromEntries(users.slice(1).map((u) => [u.id, 3])),
    class: { name: big },
  }));
  const many = Array.from({ length: 20 }, (_, i) => ({ key: `k${i}`, path: `v${i}` }));
  const m = createMembers({
    actors: () => list, users: () => users,
    getProperty: () => big, log: { debug() {} },
  });
  const frame = m.answer({ ...REQUEST, fields: many });
  const size = new TextEncoder().encode(JSON.stringify(frame)).length;
  assert.ok(size < MAX_FRAME_BYTES, `size ${size}`);
  assert.ok(frame.data.actors.length > 0 && frame.data.actors.length < 50);
});

test("nothing from the world is logged", () => {
  const logs = [];
  members([actor("A1", { name: "SECRET-NAME" })], logs).answer(REQUEST);
  members([actor("A1")], logs).answer({ ...REQUEST, fields: [{ key: "x", path: "bad path" }] });
  assert.ok(!JSON.stringify(logs).includes("SECRET-NAME"));
  assert.ok(!JSON.stringify(logs).includes("Brenna"));
});

// ---- through the link: holder only ----

function linked() {
  FakeSocket.instances = [];
  const requests = [];
  const link = createLink({
    WebSocket: FakeSocket, setTimeout: () => ({}), clearTimeout() {}, now: () => 0,
    url: "wss://qb.example/api/foundry/ws", moduleVersion: "4.8.0",
    isGM: () => true, role: () => 4,
    identity: () => ({ world: { id: "w1" }, user: { id: "u1", name: "Ryan", role: 4 } }),
    getToken: () => "tok", setToken() {}, setCampaign() {}, onChange() {},
    onRequest: (f) => requests.push(f),
    log: { debug() {} },
  });
  link.start();
  const sock = FakeSocket.instances.at(-1);
  sock.open();
  return { link, sock, requests };
}

test("a request frame reaches the hook only while holding", () => {
  const { sock, requests } = linked();
  sock.receive(REQUEST);
  assert.equal(requests.length, 0);
  sock.receive({ type: "standby", held_by: "Other" });
  sock.receive(REQUEST);
  assert.equal(requests.length, 0);
  sock.receive({ type: "holder" });
  sock.receive(REQUEST);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].name, "actors");
});
