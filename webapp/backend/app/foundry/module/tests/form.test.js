import { test } from "node:test";
import assert from "node:assert/strict";
import { createLink, State } from "../scripts/link.js";
import { pairingView, messageKeyToShow } from "../scripts/form.js";

test("no token: only 'not paired yet', and no unpaired message", () => {
  const v = pairingView({ token: "", campaign: "" });
  assert.equal(v.notPaired, true);
  assert.equal(v.showCampaign, false);
  assert.equal(messageKeyToShow({ token: "", state: { status: State.NOT_CONNECTED, messageKey: "" } }), "");
});

test("a token and a campaign name show 'Paired with' in every link state", () => {
  for (const status of Object.values(State)) {
    const v = pairingView({ token: "t", campaign: "The Reach" });
    assert.equal(v.showCampaign, true, status);
    assert.equal(v.notPaired, false, status);
    assert.equal(v.campaign, "The Reach");
  }
});

test("a token without a stored name shows neither line", () => {
  const v = pairingView({ token: "t", campaign: "" });
  assert.equal(v.showCampaign, false);
  assert.equal(v.notPaired, false);
});

test("the unpaired message is hidden while a token is held, shown after an unpair", () => {
  const state = { status: State.NOT_CONNECTED, messageKey: "unpaired" };
  assert.equal(messageKeyToShow({ token: "t", state }), "");
  assert.equal(messageKeyToShow({ token: "", state }), "unpaired");
});

class FakeSocket {
  static instances = [];
  constructor() { this.readyState = 0; FakeSocket.instances.push(this); }
  send() {}
  close() { this.readyState = 3; }
  open() { this.readyState = 1; this.onopen?.(); }
  drop(code) { this.readyState = 3; this.onclose?.({ code }); }
}

function linkWith(initialToken) {
  let token = initialToken;
  const states = [];
  const link = createLink({
    WebSocket: FakeSocket, setTimeout: () => 1, clearTimeout() {}, now: () => 0,
    url: "ws://x", moduleVersion: "1", isGM: () => true, role: () => 4,
    identity: () => ({ world: {}, user: {} }),
    getToken: () => token, setToken: (v) => { token = v; }, setCampaign() {},
    onChange: (s) => states.push(s), log: { debug() {} },
  });
  return { link, states };
}

test("starting with no token never sets the unpaired message", () => {
  const { link, states } = linkWith("");
  link.start();
  assert.equal(states.at(-1).status, State.NOT_CONNECTED);
  assert.equal(states.at(-1).messageKey, "");
});

test("a 4401 that clears a token sets the unpaired message", () => {
  FakeSocket.instances.length = 0;
  const { link, states } = linkWith("tok");
  link.start();
  const sock = FakeSocket.instances.at(-1);
  sock.open();
  sock.drop(4401);
  assert.equal(states.at(-1).messageKey, "unpaired");
});
