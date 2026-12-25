import { test } from "node:test";
import assert from "node:assert/strict";
import { createApplier, imgAllowed, KINDS } from "../scripts/apply.js";

const ORIGIN = "http://localhost:5173";
const SIGNED = `${ORIGIN}/api/foundry/img/${"A".repeat(64)}.png`;

function world() {
  const w = { actors: [], journals: [], n: 0, jn: 0, pn: 0, creates: [], jcreates: [], jupdates: [], pageUpdates: [], pageCreates: [], pageDeletes: [], folders: 0, updates: [] };
  const mkPage = (data) => {
    const page = { id: `P${++w.pn}`, ...data };
    page.update = async (patch) => { w.pageUpdates.push({ name: page.name, patch }); };
    return page;
  };
  w.mkPage = mkPage;
  w.deps = {
    actors: () => w.actors,
    getActor: (id) => w.actors.find((a) => a.id === id) ?? null,
    createActor: async (data) => { const a = { id: `A${++w.n}`, uuid: `Actor.A${w.n}`, ...data }; w.creates.push(data); w.actors.push(a); return a; },
    updateActor: async (actor, patch) => { w.updates.push(patch); Object.assign(actor, patch); return actor; },
    fromCompendium: async () => null,
    log: { debug: () => {} },
    actorTypes: () => ["base", "npc"],
    journals: () => w.journals,
    journalFolder: async () => { w.folders++; return "FOLDER1"; },
    createJournal: async (data) => {
      const j = { id: `J${++w.jn}`, uuid: `JournalEntry.J${w.jn}`, ...data, pages: { contents: (data.pages ?? []).map(mkPage) } };
      w.jcreates.push(data); w.journals.push(j); return j;
    },
    updateJournal: async (j, patch) => { w.jupdates.push(patch); Object.assign(j, patch); return j; },
    createPage: async (j, data) => { w.pageCreates.push(data); j.pages.contents.push(mkPage(data)); },
    deletePage: async (p) => { w.pageDeletes.push(p.name); },
    origin: ORIGIN,
  };
  w.applier = createApplier(w.deps);
  return w;
}

const page = (name, html, level) => ({ name, html, ownership: { default: level } });
const jdoc = (over = {}) => ({
  name: "The Sea Wall",
  ownership: { default: 2 },
  pages: [page("For the table", "<p>A wall.</p>", 2), page("GM notes", "<p>A door.</p>", 0)],
  flags: { "quest-board": { link: "L1" } },
  ...over,
});
const jcreate = (id = "c1", document = jdoc()) => ({ id, kind: "create_journal", payload: { document_type: "JournalEntry", document } });
const jupdate = (id, documentId, document = jdoc()) => ({ id, kind: "update_journal", payload: { document_type: "JournalEntry", document_id: documentId, document } });

test("the allowlist grows by the journal kinds, the three character kinds and showing a scene and a handout only", () => {
  assert.deepEqual([...KINDS], ["create_actor", "update_actor", "create_journal", "update_journal", "create_character", "update_character", "set_play", "view_scene", "show_journal"]);
});

test("create_journal makes one journal in the Wayside Table folder with both pages", async () => {
  const w = world();
  const r = await w.applier.apply(jcreate());
  assert.equal(r.ok, true);
  assert.deepEqual(r.frame.result, { document_id: "J1", uuid: "JournalEntry.J1", duplicate: false, created: true, from_compendium: false });
  const made = w.jcreates[0];
  assert.deepEqual(Object.keys(made).sort(), ["flags", "folder", "name", "ownership", "pages"]);
  assert.equal(made.folder, "FOLDER1");
  assert.deepEqual(made.ownership, { default: 2 });
  assert.deepEqual(made.flags, { "quest-board": { link: "L1", command: "c1" } });
  assert.deepEqual(made.pages.map((p) => [p.name, p.ownership.default, p.type]), [["For the table", 2, "text"], ["GM notes", 0, "text"]]);
  assert.equal(made.pages[0].text.content, "<p>A wall.</p>");
  assert.equal(made.pages[0].flags["quest-board"].page, true);
});

test("applied once: a repeat of the command, or of the link, makes nothing more", async () => {
  const w = world();
  await w.applier.apply(jcreate("c1"));
  const again = await w.applier.apply(jcreate("c1"));
  assert.equal(again.frame.result.duplicate, true);
  const sameLink = await w.applier.apply(jcreate("c2"));
  assert.equal(sameLink.frame.result.duplicate, true);
  assert.equal(w.jcreates.length, 1);
  assert.equal(w.folders, 1);
});

test("ownership is only ever 0 or 2: owner (3), inherit and junk are refused", async () => {
  for (const bad of [3, 1, -1, "2", null, undefined, 2.5]) {
    const w = world();
    const r = await w.applier.apply(jcreate("c1", jdoc({ ownership: { default: bad } })));
    assert.equal(r.frame.error_code, "invalid", String(bad));
    const p = await w.applier.apply(jcreate("c2", jdoc({ pages: [page("For the table", "x", bad)] })));
    assert.equal(p.frame.error_code, "invalid", String(bad));
    assert.equal(w.jcreates.length, 0);
  }
  const w = world();
  const extra = await w.applier.apply(jcreate("c1", jdoc({ ownership: { default: 2, "user-1": 3 } })));
  assert.equal(extra.frame.error_code, "invalid");
  const named = await w.applier.apply(jcreate("c2", jdoc({ pages: [{ name: "For the table", html: "x", ownership: { default: 2, u: 3 } }] })));
  assert.equal(named.frame.error_code, "invalid");
  assert.equal(w.jcreates.length, 0);
});

test("only our two page names, in order, once each, within the size limit", async () => {
  const w = world();
  const cases = [
    jdoc({ pages: [] }),
    jdoc({ pages: [page("Other", "x", 0)] }),
    jdoc({ pages: [page("GM notes", "x", 0), page("For the table", "x", 2)] }),
    jdoc({ pages: [page("For the table", "x", 2), page("For the table", "y", 2)] }),
    jdoc({ pages: [page("For the table", "a".repeat(200 * 1024 + 1), 2)] }),
    jdoc({ name: "" }),
    jdoc({ flags: {} }),
  ];
  for (const [i, d] of cases.entries()) {
    const r = await w.applier.apply(jcreate(`c${i}`, d));
    assert.equal(r.frame.error_code, "invalid", `case ${i}`);
  }
  assert.equal(w.jcreates.length, 0);
});

test("a journal needs the JournalEntry document type, and an actor refuses it", async () => {
  const w = world();
  const wrong = await w.applier.apply({ id: "a", kind: "create_journal", payload: { document_type: "Actor", document: jdoc() } });
  assert.equal(wrong.frame.error_code, "not_allowed");
  const none = await w.applier.apply({ id: "b", kind: "create_journal", payload: { document: jdoc() } });
  assert.equal(none.frame.error_code, "not_allowed");
  const actor = await w.applier.apply({ id: "c", kind: "create_actor", payload: { document_type: "JournalEntry", document: { name: "A", flags: { "quest-board": { link: "L" } } } } });
  assert.equal(actor.frame.error_code, "not_allowed");
});

test("a module without journal deps refuses, and makes nothing", async () => {
  const w = world();
  const bare = createApplier({ ...w.deps, journals: undefined, createJournal: undefined, journalFolder: undefined });
  const r = await bare.apply(jcreate());
  assert.equal(r.frame.error_code, "not_allowed");
});

test("update rewrites both pages by name and the ownership, and touches nothing else", async () => {
  const w = world();
  await w.applier.apply(jcreate());
  const r = await w.applier.apply(jupdate("u1", "J1", jdoc({
    name: "Renamed",
    ownership: { default: 0 },
    pages: [page("For the table", "<p>New</p>", 0), page("GM notes", "<p>New GM</p>", 0)],
  })));
  assert.equal(r.ok, true);
  assert.deepEqual(r.frame.result, { document_id: "J1", uuid: "JournalEntry.J1", duplicate: false, created: false, from_compendium: false });
  assert.deepEqual(w.jupdates, [{ name: "Renamed", ownership: { default: 0 } }]);
  assert.deepEqual(w.pageUpdates, [
    { name: "For the table", patch: { "text.content": "<p>New</p>", ownership: { default: 0 } } },
    { name: "GM notes", patch: { "text.content": "<p>New GM</p>", ownership: { default: 0 } } },
  ]);
  assert.equal(w.jcreates.length, 1);
});

test("update adds the GM page when it is new and removes it when it is gone", async () => {
  const w = world();
  await w.applier.apply(jcreate("c1", jdoc({ pages: [page("For the table", "<p>A</p>", 2)] })));
  await w.applier.apply(jupdate("u1", "J1")); // now with GM notes
  assert.equal(w.pageCreates.length, 1);
  assert.equal(w.pageCreates[0].name, "GM notes");
  assert.equal(w.pageCreates[0].ownership.default, 0);
  await w.applier.apply(jupdate("u2", "J1", jdoc({ pages: [page("For the table", "<p>A</p>", 2)] })));
  assert.deepEqual(w.pageDeletes, ["GM notes"]);
});

test("a page the GM added is never touched, even under one of our names", async () => {
  const w = world();
  await w.applier.apply(jcreate("c1", jdoc({ pages: [page("For the table", "<p>A</p>", 2)] })));
  const j = w.journals[0];
  const theirs = w.mkPage({ name: "GM notes", text: { content: "mine" } }); // no quest-board flag
  j.pages.contents.push(theirs);
  await w.applier.apply(jupdate("u1", "J1", jdoc({ pages: [page("For the table", "<p>A</p>", 2)] })));
  assert.deepEqual(w.pageDeletes, []);
  await w.applier.apply(jupdate("u2", "J1"));
  // Our GM page is added beside the GM's own, whose content is untouched.
  assert.equal(w.pageCreates.length, 1);
  assert.ok(!w.pageUpdates.some((u) => u.name === "GM notes"));
});

test("a journal without our link flag is never touched", async () => {
  const w = world();
  w.journals.push({ id: "THEIRS", uuid: "JournalEntry.THEIRS", flags: {}, pages: { contents: [] } });
  const r = await w.applier.apply(jupdate("u1", "THEIRS"));
  assert.equal(r.frame.error_code, "not_allowed");
  assert.equal(w.jupdates.length, 0);
  assert.equal(w.jcreates.length, 0);
  // Not found by the link flag either: a foreign journal carrying no link.
  w.journals.push({ id: "T2", flags: { other: { link: "L1" } }, pages: { contents: [] } });
  const again = await w.applier.apply(jupdate("u2", "GONE"));
  assert.equal(again.ok, true);
  assert.equal(again.frame.result.created, true);
});

test("update finds the journal by link when the id is gone, and makes it again when both are", async () => {
  const w = world();
  await w.applier.apply(jcreate());
  const byLink = await w.applier.apply(jupdate("u1", "GONE"));
  assert.equal(byLink.frame.result.document_id, "J1");
  assert.equal(byLink.frame.result.created, false);
  w.journals.length = 0;
  const made = await w.applier.apply(jupdate("u2", "GONE"));
  assert.equal(made.frame.result.created, true);
  assert.equal(w.jcreates.length, 2);
});

test("an update without a document id is refused", async () => {
  const w = world();
  const r = await w.applier.apply({ id: "u", kind: "update_journal", payload: { document_type: "JournalEntry", document: jdoc() } });
  assert.equal(r.frame.error_code, "invalid");
});

// ── Pictures ─────────────────────────────────────────────────────────────────

test("imgAllowed accepts this Wayside Table's own picture links, and only those", () => {
  assert.equal(imgAllowed(SIGNED, ORIGIN), true);
  for (const ext of ["webp", "png", "jpg", "jpeg", "gif", "avif"]) {
    assert.equal(imgAllowed(`${ORIGIN}/api/foundry/img/${"A".repeat(64)}.${ext}`, ORIGIN), true, ext);
  }
  assert.equal(imgAllowed(SIGNED, `${ORIGIN}/`), true);
  for (const bad of [
    `${ORIGIN}/api/foundry/img/`,
    `${ORIGIN}/api/foundry/img/../ws`,
    `${ORIGIN}/api/foundry/img/a/b`,
    `${ORIGIN}/api/foundry/img/abc?x=1`,
    `${ORIGIN}/api/foundry/img/abc.png?v=1`,
    `${ORIGIN}/api/foundry/img/abc`,
    `${ORIGIN}/api/foundry/img/abc.`,
    `${ORIGIN}/api/foundry/img/abc.svg`,
    `${ORIGIN}/api/foundry/img/abc.png.svg`,
    `${ORIGIN}/api/foundry/img/abc.PNG`,
    `${ORIGIN}/api/foundry/img/.png`,
    `${ORIGIN}/api/foundry/img/a/b.png`,
    `${ORIGIN}/api/foundry/img/..%2Fws.png`,
    `${ORIGIN}/api/foundry/img/abc.png#x`,
    `${ORIGIN}/api/foundry/imgx/abc`,
    `${ORIGIN}/api/campaigns/1/files/2`,
    `${ORIGIN}.evil.example/api/foundry/img/abc`,
    `http://other.example/api/foundry/img/abc`,
    "http://localhost:5173",
    "javascript:alert(1)",
    "data:image/png;base64,AA",
    "../x",
    // These pass the prefix rule, so only the ".." check refuses them.
    "systems/../x.png",
    "modules/a/../../x.png",
    "",
    null,
  ]) {
    assert.equal(imgAllowed(bad, ORIGIN), false, String(bad));
  }
  // Without an origin only today's rules apply.
  assert.equal(imgAllowed(SIGNED), false);
  assert.equal(imgAllowed("https://example.org/a.png"), true);
  assert.equal(imgAllowed("systems/pf2e/a.webp"), true);
  assert.equal(imgAllowed("http://example.org/a.png", ORIGIN), false);
});

const adoc = (over = {}) => ({ name: "Odile", type: "npc", system: { x: 1 }, flags: { "quest-board": { link: "L9" } }, ...over });
const acreate = (id, document) => ({ id, kind: "create_actor", payload: { document, compendium: null } });

test("an actor's token texture is set on create and update, and is the only token field", async () => {
  const w = world();
  const r = await w.applier.apply(acreate("a1", adoc({ img: SIGNED, prototypeToken: { texture: { src: SIGNED } } })));
  assert.equal(r.ok, true);
  assert.deepEqual(w.creates[0].prototypeToken, { texture: { src: SIGNED } });
  assert.equal(w.creates[0].img, SIGNED);

  const u = await w.applier.apply({
    id: "a2", kind: "update_actor",
    payload: { document_id: "A1", document: adoc({ img: SIGNED, prototypeToken: { texture: { src: "https://example.org/b.png" } } }) },
  });
  assert.equal(u.ok, true);
  assert.equal(w.updates[0]["prototypeToken.texture.src"], "https://example.org/b.png");
  assert.deepEqual(Object.keys(w.updates[0]).sort(), ["img", "name", "prototypeToken.texture.src", "system"]);
});

test("a token with anything but an allowed texture src is refused", async () => {
  const w = world();
  const cases = [
    { texture: { src: "javascript:alert(1)" } },
    { texture: { src: "http://evil.example/a.png" } },
    { texture: { src: SIGNED, scaleX: 5 } },
    { texture: { src: SIGNED }, ownership: { default: 3 } },
    { texture: "x" },
    { name: "x" },
    "x",
    [],
  ];
  for (const [i, token] of cases.entries()) {
    const r = await w.applier.apply(acreate(`t${i}`, adoc({ prototypeToken: token })));
    assert.equal(r.frame.error_code, "invalid", `case ${i}`);
  }
  assert.equal(w.creates.length, 0);
});

test("an own picture link is allowed as an actor's img, over plain http", async () => {
  const w = world();
  const r = await w.applier.apply(acreate("a1", adoc({ img: SIGNED })));
  assert.equal(r.ok, true);
  const other = createApplier({ ...w.deps, origin: "http://elsewhere.example" });
  const refused = await other.apply(acreate("a2", adoc({ img: SIGNED, flags: { "quest-board": { link: "L10" } } })));
  assert.equal(refused.frame.error_code, "invalid");
});

test("the GM's own journal beside an actor is never taken for the page's (it has our link, and no page of ours)", async () => {
  const w = world();
  const gmOnly = { id: "JGM", name: "Aldous (GM)", ownership: { default: 0 }, pages: [{ name: "Notes", flags: {} }], flags: { "quest-board": { link: "L1" } } };
  w.journals.push(gmOnly);
  for (const kind of ["create_journal", "update_journal"]) {
    const r = await w.applier.apply({ id: `c-${kind}`, kind, payload: { document_type: "JournalEntry", document_id: "Jgone", document: jdoc() } });
    assert.equal(r.ok, true);
    assert.notEqual(r.frame.result.document_id, "JGM");
  }
  assert.deepEqual(gmOnly.ownership, { default: 0 });
});
