import { test } from "node:test";
import assert from "node:assert/strict";
import {
  createPortraits, sameOriginUrl, toBase64, PORTRAIT_MAX_BYTES, PORTRAIT_TYPES,
} from "../scripts/portrait.js";
import { createMembers, FRAME_BUDGET, MAX_FRAME_BYTES } from "../scripts/members.js";

const ORIGIN = "https://foundry.example.org";
const TOKEN = "abcdefghijklmnopqrstuvwx";
const png = (n = 16) => new Uint8Array(n).fill(7);

function harness(over = {}) {
  const sent = [];
  const reads = [];
  const actors = {
    A1: { id: "A1", img: "worlds/w/a.png" },
    A2: { id: "A2", img: "worlds/w/b.png" },
    ...(over.actors ?? {}),
  };
  const portraits = createPortraits({
    getActor: (id) => actors[id] ?? null,
    allowed: over.allowed ?? ((id) => id === "A1"),
    origin: () => ORIGIN,
    readPortrait: over.readPortrait ?? (async (url, max) => { reads.push({ url, max }); return { type: "image/png", bytes: png() }; }),
    send: (frame) => sent.push(frame),
    isHolder: over.isHolder ?? (() => true),
    log: { debug: () => {} },
  });
  return { portraits, sent, reads };
}

const URL_A = `${ORIGIN}/worlds/w/a.png`;
const ask = (actor = "A1", extra = {}) => ({ type: "request", name: "portrait", actor, token: TOKEN, url: URL_A, ...extra });

test("a request for a linked actor sends its picture in one portrait frame", async () => {
  const { portraits, sent, reads } = harness();
  await portraits.request(ask());
  assert.deepEqual(reads, [{ url: `${ORIGIN}/worlds/w/a.png`, max: PORTRAIT_MAX_BYTES }]);
  assert.equal(sent.length, 1);
  assert.deepEqual(sent[0], {
    type: "event",
    name: "portrait",
    data: { actor: "A1", token: TOKEN, url: URL_A, type: "image/png", data: Buffer.from(png()).toString("base64") },
  });
});

test("an actor that is not linked or watched is refused and never read", async () => {
  const { portraits, sent, reads } = harness();
  await portraits.request(ask("A2"));
  assert.deepEqual(reads, []);
  assert.deepEqual(sent, [
    { type: "event", name: "portrait_unavailable", data: { actor: "A2", token: TOKEN, reason: "not_linked" } },
  ]);
});

test("other requests are not ours", () => {
  const { portraits } = harness();
  assert.equal(portraits.request({ type: "request", name: "actors" }), false);
  assert.equal(portraits.request(null), false);
});

test("a malformed request gets no answer at all", async () => {
  for (const bad of [ask(""), ask("A1", { token: "short" }), ask("x".repeat(65)), ask(5), ask("A1", { url: undefined }), ask("A1", { url: 5 })]) {
    const { portraits, sent, reads } = harness({ allowed: () => true });
    await portraits.request(bad);
    assert.deepEqual(sent, []);
    assert.deepEqual(reads, []);
  }
});

test("a standby browser answers nothing", async () => {
  const { portraits, sent, reads } = harness({ isHolder: () => false });
  await portraits.request(ask());
  assert.deepEqual(sent, []);
  assert.deepEqual(reads, []);
});

test("a picture off Foundry's own origin is never read", async () => {
  for (const img of ["https://evil.example.com/a.png", "//evil.example.com/a.png", "data:image/png;base64,AAAA", "http://foundry.example.org/a.png"]) {
    const { portraits, sent, reads } = harness({ actors: { A1: { id: "A1", img } } });
    await portraits.request(ask());
    assert.deepEqual(reads, []);
    assert.equal(sent[0].data.reason, "off_origin");
  }
});

test("a picture changed since the server checked it is not read or sent", async () => {
  // The actor's picture is now another same-origin file than the one asked for.
  const h = harness({ actors: { A1: { id: "A1", img: "worlds/w/other.png" } } });
  await h.portraits.request(ask());
  assert.deepEqual(h.reads, []);
  assert.deepEqual(h.sent, [
    { type: "event", name: "portrait_unavailable", data: { actor: "A1", token: TOKEN, reason: "changed" } },
  ]);
});

test("the read is only ever of the address the server sent", async () => {
  // Same picture, encoded differently by the server: still a match, and the
  // server's spelling is the one read and echoed.
  const asked = `${ORIGIN}/worlds/w/my%20pic.png`;
  const h = harness({ actors: { A1: { id: "A1", img: "worlds/w/my pic.png" } } });
  await h.portraits.request(ask("A1", { url: asked }));
  assert.deepEqual(h.reads.map((r) => r.url), [asked]);
  assert.equal(h.sent[0].data.url, asked);
});

test("an asked address off the origin, or with a query, is refused", async () => {
  for (const url of ["https://evil.example.com/worlds/w/a.png", `${URL_A}?x=1`, "not a url"]) {
    const h = harness();
    await h.portraits.request(ask("A1", { url }));
    assert.deepEqual(h.reads, []);
    assert.equal(h.sent[0].data.reason, "off_origin");
  }
});

test("a path without a picture extension is never read", async () => {
  for (const img of ["worlds/w/notes.json", "icons/svg/mystery-man.svg", "worlds/w/a.png.html"]) {
    const h = harness({ actors: { A1: { id: "A1", img } } });
    await h.portraits.request(ask("A1", { url: `${ORIGIN}/${img}` }));
    assert.deepEqual(h.reads, []);
    assert.equal(h.sent[0].data.reason, "not_image");
  }
});

test("no picture, an unreadable one, or a disallowed type is refused with a reason", async () => {
  let h = harness({ actors: { A1: { id: "A1", img: "" } } });
  await h.portraits.request(ask());
  assert.equal(h.sent[0].data.reason, "no_image");

  h = harness({ readPortrait: async () => null });
  await h.portraits.request(ask());
  assert.equal(h.sent[0].data.reason, "unreadable");

  h = harness({ readPortrait: async () => { throw new Error("login page"); } });
  await h.portraits.request(ask());
  assert.equal(h.sent[0].data.reason, "unreadable");

  h = harness({ readPortrait: async () => ({ type: "image/svg+xml", bytes: png() }) });
  await h.portraits.request(ask());
  assert.equal(h.sent[0].data.reason, "bad_type");
});

test("a picture over the cap is refused as too large, never chunked", async () => {
  let h = harness({ readPortrait: async () => ({ tooLarge: true }) });
  await h.portraits.request(ask());
  assert.deepEqual(h.sent.map((f) => [f.name, f.data.reason]), [["portrait_unavailable", "too_large"]]);

  // A reader that ignores the cap is caught too.
  h = harness({ readPortrait: async () => ({ type: "image/webp", bytes: png(PORTRAIT_MAX_BYTES + 1) }) });
  await h.portraits.request(ask());
  assert.deepEqual(h.sent.map((f) => [f.name, f.data.reason]), [["portrait_unavailable", "too_large"]]);
});

test("the largest allowed picture still fits one frame under the transport cap", async () => {
  const { portraits, sent } = harness({ readPortrait: async () => ({ type: "image/webp", bytes: png(PORTRAIT_MAX_BYTES) }) });
  await portraits.request(ask("A1", { max_bytes: 10 ** 9 }));
  assert.equal(sent[0].name, "portrait");
  const size = new TextEncoder().encode(JSON.stringify(sent[0])).length;
  assert.ok(size <= FRAME_BUDGET && FRAME_BUDGET < MAX_FRAME_BYTES, `frame is ${size} bytes`);
});

test("the server may ask for less than the default cap, never more", async () => {
  const h = harness();
  await h.portraits.request(ask("A1", { max_bytes: 1000 }));
  await h.portraits.request(ask("A1", { max_bytes: 10 ** 9 }));
  assert.deepEqual(h.reads.map((r) => r.max), [1000, PORTRAIT_MAX_BYTES]);
});

test("losing the link while the picture is read sends nothing", async () => {
  let holder = true;
  const { portraits, sent } = harness({
    isHolder: () => holder,
    readPortrait: async () => { holder = false; return { type: "image/png", bytes: png() }; },
  });
  await portraits.request(ask());
  assert.deepEqual(sent, []);
});

test("sameOriginUrl resolves paths on the origin only", () => {
  assert.equal(sameOriginUrl("worlds/w/a.png", ORIGIN), `${ORIGIN}/worlds/w/a.png`);
  assert.equal(sameOriginUrl("/worlds/w/a.png", ORIGIN), `${ORIGIN}/worlds/w/a.png`);
  assert.equal(sameOriginUrl(`${ORIGIN}/a.webp`, ORIGIN), `${ORIGIN}/a.webp`);
  assert.equal(sameOriginUrl("https://foundry.example.org:8443/a.png", ORIGIN), null);
  assert.equal(sameOriginUrl("blob:https://foundry.example.org/x", ORIGIN), null);
  assert.equal(sameOriginUrl(null, ORIGIN), null);
});

test("toBase64 matches Node's encoder across chunk boundaries", () => {
  const bytes = new Uint8Array(0x8000 * 2 + 5).map((_, i) => i % 251);
  assert.equal(toBase64(bytes), Buffer.from(bytes).toString("base64"));
  assert.deepEqual([...PORTRAIT_TYPES].sort(), ["image/gif", "image/jpeg", "image/png", "image/webp"]);
});

test("members.listed names exactly the actors in the last snapshot sent", () => {
  const members = createMembers({
    actors: () => [
      { id: "P1", name: "Pc", type: "character", ownership: { p1: 3 } },
      { id: "N1", name: "Npc", type: "npc", ownership: { p1: 3 } },
      { id: "G1", name: "Gm's", type: "character", ownership: { gm1: 3 } },
    ],
    users: () => [{ id: "gm1", name: "Ryan", isGM: true }, { id: "p1", name: "Brenna", isGM: false }],
    getProperty: () => undefined,
    log: { debug: () => {} },
  });
  assert.equal(members.listed("P1"), false);
  members.answer({ type: "request", name: "actors", fields: [{ key: "level", path: "system.level" }] });
  assert.equal(members.listed("P1"), true);
  assert.equal(members.listed("N1"), false);
  assert.equal(members.listed("G1"), false);
});
