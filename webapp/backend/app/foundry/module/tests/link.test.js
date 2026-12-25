import { test } from "node:test";
import assert from "node:assert/strict";
import { createLink, normaliseCode, State } from "../scripts/link.js";

class FakeSocket {
  static instances = [];
  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sent = [];
    FakeSocket.instances.push(this);
  }
  send(data) { this.sent.push(JSON.parse(data)); }
  close() { this.readyState = 3; }
  // test helpers
  open() { this.readyState = 1; this.onopen?.(); }
  receive(frame) { this.onmessage?.({ data: JSON.stringify(frame) }); }
  drop(code) { this.readyState = 3; this.onclose?.({ code }); }
}

function setup({ isGM = true, role = 4, token = "", socket = FakeSocket } = {}) {
  FakeSocket.instances = [];
  const env = { token, campaign: "", clock: 0, timers: [], states: [], logs: [] };
  const deps = {
    WebSocket: socket,
    setTimeout: (fn, ms) => { const t = { fn, ms, live: true }; env.timers.push(t); return t; },
    clearTimeout: (t) => { if (t) t.live = false; },
    now: () => env.clock,
    url: "wss://qb.example/api/foundry/ws",
    moduleVersion: "4.8.0",
    isGM: () => isGM,
    role: () => role,
    identity: () => ({
      world: { id: "w1", title: "World", system_id: "pf2e", system_version: "8.7.0", core_version: "14.369" },
      user: { id: "u1", name: "Ryan", role },
    }),
    getToken: () => env.token,
    setToken: (v) => { env.token = v; },
    setCampaign: (v) => { env.campaign = v; },
    onChange: (s) => env.states.push(s),
    log: { debug: (...a) => env.logs.push(a) },
  };
  env.link = createLink(deps);
  env.sock = () => FakeSocket.instances.at(-1);
  env.fire = () => { const t = env.timers.filter((x) => x.live).at(-1); t.live = false; t.fn(); return t.ms; };
  env.status = () => env.link.state.status;
  return env;
}

test("normaliseCode accepts both shapes", () => {
  assert.equal(normaliseCode("abcdefgh"), "ABCD-EFGH");
  assert.equal(normaliseCode(" ABCD-EFGH "), "ABCD-EFGH");
  assert.equal(normaliseCode("abc"), null);
  assert.equal(normaliseCode("abcd-efg!"), null);
});

test("pair sends a pair frame, stores token and campaign, then follows holder", () => {
  const e = setup();
  assert.ok(e.link.pair("abcdefgh"));
  e.sock().open();
  const first = e.sock().sent[0];
  assert.equal(first.type, "pair");
  assert.equal(first.code, "ABCD-EFGH");
  assert.equal(first.module_version, "4.8.0");
  assert.equal(first.world.system_id, "pf2e");
  assert.equal(first.user.role, 4);
  e.sock().receive({ type: "paired", token: "tok-1", campaign: { id: "c", name: "Amberwake" } });
  assert.equal(e.token, "tok-1");
  assert.equal(e.campaign, "Amberwake");
  e.sock().receive({ type: "holder" });
  assert.equal(e.status(), State.CONNECTED);
});

test("a stored token sends hello on start and again on reconnect", () => {
  const e = setup({ token: "tok-1" });
  e.link.start();
  e.sock().open();
  assert.equal(e.sock().sent[0].type, "hello");
  assert.equal(e.sock().sent[0].token, "tok-1");
  e.sock().drop(1006);
  e.fire();
  e.sock().open();
  assert.equal(e.sock().sent[0].type, "hello");
  assert.equal(FakeSocket.instances.length, 2);
});

test("holder and standby change state", () => {
  const e = setup({ token: "t" });
  e.link.start();
  e.sock().open();
  e.sock().receive({ type: "standby", held_by: "Sam" });
  assert.equal(e.status(), State.WAITING);
  assert.equal(e.link.state.heldBy, "Sam");
  e.sock().receive({ type: "holder" });
  assert.equal(e.status(), State.CONNECTED);
  assert.equal(e.link.state.heldBy, null);
});

test("ping is answered with pong", () => {
  const e = setup({ token: "t" });
  e.link.start();
  e.sock().open();
  e.sock().receive({ type: "ping" });
  assert.deepEqual(e.sock().sent.at(-1), { type: "pong" });
});

test("command frames are ignored, logged by type only", () => {
  const e = setup({ token: "SECRET-TOKEN" });
  e.link.start();
  e.sock().open();
  e.sock().receive({ type: "command", id: "x", kind: "create_actor", payload: { name: "PRIVATE" } });
  const logged = JSON.stringify(e.logs);
  assert.ok(logged.includes("command"));
  assert.ok(!logged.includes("PRIVATE"));
  assert.equal(e.sock().sent.length, 1); // only the hello
});

test("4401 clears the token and shows the server's message, no reconnect", () => {
  const e = setup({ token: "t" });
  e.campaign = "Amberwake";
  e.link.start();
  e.sock().open();
  e.sock().receive({ type: "error", code: "unpaired", message: "Pair it again." });
  e.sock().drop(4401);
  assert.equal(e.token, "");
  assert.equal(e.campaign, "");
  assert.equal(e.link.state.message, "Pair it again.");
  assert.equal(e.timers.filter((x) => x.live).length, 0);
});

test("4403 and 4409 show the message and do not reconnect", () => {
  for (const code of [4403, 4409]) {
    const e = setup({ token: "t" });
    e.link.start();
    e.sock().open();
    e.sock().receive({ type: "error", code: "x", message: `Message ${code}` });
    e.sock().drop(code);
    assert.equal(e.link.state.message, `Message ${code}`);
    assert.equal(e.status(), State.NOT_CONNECTED);
    assert.equal(e.timers.filter((x) => x.live).length, 0);
    assert.equal(e.token, "t"); // only 4401 clears it
  }
});

test("backoff runs 1, 2, 4, 8, 16, 30, 30 seconds", () => {
  const e = setup({ token: "t" });
  e.link.start();
  const delays = [];
  for (let i = 0; i < 7; i++) {
    e.sock().drop(1006); // never opened, so never stable
    delays.push(e.fire());
  }
  assert.deepEqual(delays, [1000, 2000, 4000, 8000, 16000, 30000, 30000]);
});

test("backoff resets after a connection held 60 seconds", () => {
  const e = setup({ token: "t" });
  e.link.start();
  e.sock().drop(1006); assert.equal(e.fire(), 1000);
  e.sock().drop(1006); assert.equal(e.fire(), 2000);
  e.sock().open();
  e.clock += 60_000;
  e.sock().drop(1006);
  assert.equal(e.fire(), 1000);
  // a short connection does not reset
  e.sock().open();
  e.clock += 59_999;
  e.sock().drop(1006);
  assert.equal(e.fire(), 2000);
});

test("a non-GM opens no socket", () => {
  const e = setup({ isGM: false, token: "t" });
  e.link.start();
  assert.equal(e.link.pair("ABCD-EFGH"), false);
  assert.equal(FakeSocket.instances.length, 0);
});

test("an assistant GM cannot pair (role must be 4)", () => {
  const e = setup({ role: 3 });
  assert.equal(e.link.pair("ABCD-EFGH"), false);
  assert.equal(FakeSocket.instances.length, 0);
  assert.equal(e.link.state.messageKey, "notGm");
});

test("a malformed code opens nothing", () => {
  const e = setup();
  assert.equal(e.link.pair("nope"), false);
  assert.equal(FakeSocket.instances.length, 0);
});

test("forget clears token and campaign and closes the socket", () => {
  const e = setup({ token: "t" });
  e.campaign = "Amberwake";
  e.link.start();
  const s = e.sock();
  s.open();
  e.link.forget();
  assert.equal(e.token, "");
  assert.equal(e.campaign, "");
  assert.equal(s.readyState, 3);
  assert.equal(e.timers.filter((x) => x.live).length, 0);
});

test("the token and code never reach the logger", () => {
  const e = setup({ token: "SECRET-TOKEN" });
  e.link.start();
  e.sock().open();
  e.sock().receive({ type: "mystery", token: "SECRET-TOKEN" });
  e.sock().receive({ type: "paired", token: "NEW-SECRET", campaign: { name: "C" } });
  e.sock().onerror?.({ message: "SECRET-TOKEN" });
  e.link.pair("ABCD-EFGH");
  e.sock().open();
  const logged = JSON.stringify(e.logs);
  assert.ok(!logged.includes("SECRET"));
  assert.ok(!logged.includes("ABCD"));
});

test("a mistyped code keeps the pairing this browser has, and goes back to it (#1776)", () => {
  const e = setup({ token: "tok-1" });
  e.campaign = "Amberwake";
  e.link.start();
  e.sock().open();
  e.sock().receive({ type: "holder" });
  assert.ok(e.link.pair("ABCD-EFGH"));
  e.sock().open();
  e.sock().receive({ type: "error", code: "bad_code", message: "That code has expired." });
  e.sock().drop(4401);
  assert.equal(e.token, "tok-1");
  assert.equal(e.campaign, "Amberwake");
  assert.equal(e.link.state.message, "That code has expired.");
  e.fire();
  e.sock().open();
  assert.deepEqual([e.sock().sent[0].type, e.sock().sent[0].token], ["hello", "tok-1"]);
  // And the pairing itself ending still clears it.
  e.sock().drop(4401);
  assert.equal(e.token, "");
});

test("a pairing that ends just after a good code is not taken for a bad one", () => {
  const e = setup({ token: "old" });
  e.link.pair("ABCD-EFGH");
  e.sock().open();
  e.sock().receive({ type: "paired", token: "new", campaign: { name: "Amberwake" } });
  e.sock().drop(4401);
  assert.equal(e.token, "");
});

test("an address the browser refuses is said, and not tried again (#1776)", () => {
  const e = setup({ token: "t", socket: class { constructor() { throw new Error("SecurityError"); } } });
  e.link.start();
  assert.equal(e.status(), State.NOT_CONNECTED);
  assert.equal(e.link.state.messageKey, "refused");
  assert.equal(e.timers.filter((x) => x.live).length, 0);
});
