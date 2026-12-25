import { test } from "node:test";
import assert from "node:assert/strict";
import { createHandouts, htmlToText, wrapShows } from "../scripts/handouts.js";
import { createApplier, checkShowDocument, ownershipPatch } from "../scripts/apply.js";

// Handouts both ways (#1382, D389) and "Previously on..." (D390).

function reporter({ holder = true } = {}) {
  const sent = [];
  return { sent, h: createHandouts({ send: (f) => sent.push(f), isHolder: () => holder, log: { debug() {} } }) };
}
const page = (over) => ({ type: "text", name: "P", ownership: { default: -1 }, text: { content: "<p>Wanted: <b>Odile</b> &amp; crew.</p><p>Reward: 50 gp</p>" }, ...over });
const entry = (pages, over = {}) => ({ documentName: "JournalEntry", name: "The warrant", pages, flags: {}, ownership: { default: 2 }, ...over });

test("htmlToText keeps paragraphs and drops tags and entities", () => {
  assert.equal(htmlToText("<p>A &amp; B</p><p>C<br>D</p>"), "A & B\n\nC\nD");
  assert.equal(htmlToText(null), "");
});

test("a journal shown to everyone is reported with its title and text", () => {
  const { sent, h } = reporter();
  h.entry(entry([page()]), { users: [], force: true });
  assert.deepEqual(sent, [{ type: "event", name: "handout_shown", data: { kind: "journal", title: "The warrant", text: "Wanted: Odile & crew.\n\nReward: 50 gp", image: null } }]);
});

test("only the pages players can observe are reported: a GM-only page's text stays out", () => {
  const { sent, h } = reporter();
  const secret = page({ text: { content: "<p>GM only: the Crown's spy</p>" }, ownership: { default: 0 } });
  const open = page({ text: { content: "<p>Public notice</p>" }, ownership: { default: 2 } });
  const inherits = page({ text: { content: "<p>Inherited</p>" } });
  h.entry(entry([secret, open, inherits]), { users: [], force: true });
  assert.equal(sent[0].data.text, "Public notice\n\nInherited");
  assert.doesNotMatch(JSON.stringify(sent), /Crown/);
});

test("a journal that is GM-only inherits nothing: its inheriting pages stay out", () => {
  const { sent, h } = reporter();
  assert.equal(h.entry(entry([page(), page()], { ownership: { default: 0 } }), { force: true }), null);
  assert.equal(sent.length, 0);
});

test("a journal whose pages are all GM-only reports nothing at all", () => {
  const { sent, h } = reporter();
  const gm = (t) => page({ text: { content: `<p>${t}</p>` }, ownership: { default: 0 } });
  assert.equal(h.entry(entry([gm("a"), gm("b")]), { force: true }), null);
  assert.equal(sent.length, 0);
});

test("a single private page shown reports nothing, and an inheriting one follows its journal", () => {
  const { sent, h } = reporter();
  const parent = entry([], { ownership: { default: 0 } });
  const priv = { documentName: "JournalEntryPage", name: "Notes", parent, type: "text", ownership: { default: 0 }, text: { content: "secret" } };
  assert.equal(h.entry(priv, { force: true }), null);
  assert.equal(h.entry({ ...priv, ownership: { default: -1 } }, { force: true }), null);
  const open = entry([], { ownership: { default: 2 } });
  h.entry({ ...priv, parent: open, ownership: { default: -1 }, text: { content: "<p>fine</p>" } }, {});
  assert.equal(sent.length, 1);
  assert.equal(sent[0].data.text, "fine");
});

test("a GM-only image page is not reported either", () => {
  const { h } = reporter();
  const img = { type: "image", src: "https://example.test/s.png", ownership: { default: 0 } };
  assert.equal(h.entry(entry([img]), {}), null);
});

test("a page shown alone is titled by the page, and an image page gives its https address", () => {
  const { sent, h } = reporter();
  const parent = entry([]);
  h.entry({ documentName: "JournalEntryPage", name: "Map", parent, type: "image", ownership: { default: 2 }, src: "https://example.test/map.webp" }, {});
  assert.equal(sent[0].data.title, "Map");
  assert.equal(sent[0].data.text, "");
  assert.equal(sent[0].data.image, "https://example.test/map.webp");
  const withImage = entry([{ type: "image", ownership: { default: -1 }, src: "https://example.test/map.webp" }]);
  h.entry(withImage, {});
  assert.equal(sent[1].data.image, "https://example.test/map.webp");
});

test("a path inside the world is not sent as an image address", () => {
  const { sent, h } = reporter();
  h.image("worlds/amberwake/handouts/map.webp", { title: "The coast" });
  assert.deepEqual(sent[0].data, { kind: "image", title: "The coast", text: "", image: null });
  h.image("http://plain.test/x.png", {});
  assert.equal(sent[1].data.image, null);
  h.image("https://example.test/x.png", { caption: "A cap" });
  assert.deepEqual(sent[2].data, { kind: "image", title: "A cap", text: "", image: "https://example.test/x.png" });
});

test("core's \"All players\", which names every player, is reported", () => {
  const sent = [];
  const h = createHandouts({ send: (f) => sent.push(f), isHolder: () => true, log: { debug() {} }, playerIds: () => ["u1", "u2"] });
  assert.ok(h.entry(entry([page()]), { users: ["u1", "u2", "gm2"], force: true }));
  assert.ok(h.image("https://example.test/x.png", { users: ["u2", "u1"] }));
  assert.equal(h.entry(entry([page()]), { users: ["u1"], force: true }), null);
  assert.equal(sent.length, 2);
});

test("a show to some players is not reported", () => {
  const { sent, h } = reporter();
  assert.equal(h.entry(entry([page()]), { users: ["u1"] }), null);
  assert.equal(h.image("https://example.test/x.png", { users: ["u1"] }), null);
  assert.equal(sent.length, 0);
});

test("a journal Wayside Table made is never reported back", () => {
  const { sent, h } = reporter();
  const ours = entry([page()], { flags: { "quest-board": { link: "L1" } } });
  assert.equal(h.entry(ours, {}), null);
  const ourPage = { documentName: "JournalEntryPage", name: "x", parent: ours, type: "text", text: { content: "hi" } };
  assert.equal(h.entry(ourPage, {}), null);
  assert.equal(sent.length, 0);
});

test("a browser that is not the holder reports nothing", () => {
  const { sent, h } = reporter({ holder: false });
  h.entry(entry([page()]), {});
  assert.equal(sent.length, 0);
});

test("wrapShows reports after the original resolves, passes its result on, and wraps once", async () => {
  const { sent, h } = reporter();
  const calls = [];
  class Journal {
    static async show(doc, opts) { calls.push(["show", opts]); return doc; }
    static showImage(src) { calls.push(["image", src]); }
  }
  class ImagePopout {
    constructor() { this.options = { src: "https://example.test/p.png", window: { title: "Popout" } }; }
    shareImage() { calls.push(["share"]); }
  }
  assert.equal(wrapShows({ Journal, ImagePopout }, h), 3);
  assert.equal(wrapShows({ Journal, ImagePopout }, h), 0);
  const doc = entry([page()]);
  assert.equal(await Journal.show(doc, { users: [], force: true }), doc);
  Journal.showImage("https://example.test/i.png", { title: "Seal" });
  new ImagePopout().shareImage();
  assert.deepEqual(calls.map((c) => c[0]), ["show", "image", "share"]);
  assert.deepEqual(sent.map((f) => f.data.title), ["The warrant", "Seal", "Popout"]);
});

test("a show that fails is not reported", async () => {
  const { sent, h } = reporter();
  class Journal { static async show() { throw new Error("no"); } }
  wrapShows({ Journal }, h);
  await assert.rejects(Journal.show(entry([page()]), {}));
  assert.equal(sent.length, 0);
});

// ── Wayside Table -> Foundry: show_journal ────────────────────────────────────

function world() {
  const w = { journals: [], shown: [], added: [], n: 0 };
  const mk = (data) => {
    const j = { id: `J${++w.n}`, uuid: `JournalEntry.J${w.n}`, ...data, pages: [] };
    j.pages = (data.pages ?? []).map((p, i) => {
      const q = { ...p, id: `P${w.n}${i}` };
      q.update = async (c) => { for (const [k, v] of Object.entries(c)) { if (k === "text.content") q.text = { ...q.text, content: v }; else q[k] = v; } };
      return q;
    });
    return j;
  };
  w.applier = createApplier({
    actors: () => [],
    getActor: () => null,
    createActor: async () => ({}),
    updateActor: async () => ({}),
    fromCompendium: async () => null,
    journals: () => w.journals,
    journalFolder: async () => "F1",
    createJournal: async (d) => { const j = mk(d); w.journals.push(j); return j; },
    // Like core 14: `recursive: false` replaces a field, otherwise it merges;
    // a `-=` key inside ownership is refused, as core 14 refuses it.
    updateJournal: async (j, patch, options = {}) => {
      w.lastUpdate = patch;
      w.lastOptions = options;
      for (const [k, v] of Object.entries(patch)) {
        if (k !== "ownership") { j[k] = v; continue; }
        if (Object.keys(v).some((o) => o.startsWith("-="))) throw new Error("ownership: is not a mapping of user IDs and document permission levels");
        j.ownership = options.recursive === false ? { ...v } : { ...j.ownership, ...v };
      }
      return j;
    },
    createPage: async (j, page) => { w.added.push(page); j.pages.push(page); },
    showJournal: async (j, users) => {
      if (w.failShow) throw new Error("socket lost");
      w.shown.push({ id: j.id, users });
    },
    log: { debug() {} },
  });
  return w;
}
const body = (over = {}) => ({
  document_type: "JournalEntry",
  document: { name: "The warrant", html: "<p>Wanted</p>", ownership: { default: 2, users: {} }, flags: { "quest-board": { link: "L1" } } },
  show: true,
  show_users: [],
  revoke: false,
  ...over,
});
const doc = (own) => ({ name: "The warrant", html: "<p>Wanted</p>", ownership: own, flags: { "quest-board": { link: "L1" } } });

test("a reveal makes a journal, observable by everyone, and shows it", async () => {
  const w = world();
  const r = await w.applier.apply({ id: "c1", kind: "show_journal", payload: body() });
  assert.equal(r.ok, true);
  assert.equal(r.frame.result.created, true);
  const j = w.journals[0];
  assert.deepEqual(j.ownership, { default: 2 });
  assert.equal(j.flags["quest-board"].link, "L1");
  assert.equal(j.pages[0].text.content, "<p>Wanted</p>");
  assert.deepEqual(w.shown, [{ id: "J1", users: [] }]);
});

test("a narrower reveal: nobody by default, the linked users observe, and only they are shown it", async () => {
  const w = world();
  const p = body({ document: doc({ default: 0, users: { u1: 2, u2: 2 } }), show_users: ["u1", "u2"] });
  const r = await w.applier.apply({ id: "c1", kind: "show_journal", payload: p });
  assert.equal(r.ok, true);
  assert.deepEqual(w.journals[0].ownership, { default: 0, u1: 2, u2: 2 });
  assert.deepEqual(w.shown[0].users, ["u1", "u2"]);
});

test("revoking sets the ownership back to none for them and shows nothing", async () => {
  const w = world();
  await w.applier.apply({ id: "c1", kind: "show_journal", payload: body({ document: doc({ default: 0, users: { u1: 2 } }), show_users: ["u1"] }) });
  const r = await w.applier.apply({
    id: "c2",
    kind: "show_journal",
    payload: body({ document_id: "J1", document: { ...doc({ default: 0, users: {} }), html: "" }, show: false, revoke: true }),
  });
  assert.equal(r.ok, true);
  assert.deepEqual(w.journals[0].ownership, { default: 0 });
  assert.equal(w.journals[0].pages[0].text.content, "<p>Wanted</p>");
  assert.equal(w.shown.length, 1);
});

test("revoking a journal that is gone is quiet when its id is known, an error when not", async () => {
  const w = world();
  const gone = await w.applier.apply({ id: "c1", kind: "show_journal", payload: body({ document_id: "J9", show: false, revoke: true }) });
  assert.equal(gone.ok, true);
  assert.equal(gone.frame.result.document_id, "J9");
  const unknown = await world().applier.apply({ id: "c1", kind: "show_journal", payload: body({ show: false, revoke: true }) });
  assert.equal(unknown.ok, false);
});

test("an update rewrites the one page and shows it again, found by its link", async () => {
  const w = world();
  await w.applier.apply({ id: "c1", kind: "show_journal", payload: body() });
  const next = body({ document: { ...doc({ default: 2, users: {} }), html: "<p>New</p>" } });
  const r = await w.applier.apply({ id: "c2", kind: "show_journal", payload: next });
  assert.equal(r.ok, true);
  assert.equal(r.frame.result.created, false);
  assert.equal(w.journals.length, 1);
  assert.equal(w.journals[0].pages[0].text.content, "<p>New</p>");
  assert.equal(w.shown.length, 2);
});

test("a journal that Wayside Table did not make is never touched", async () => {
  const w = world();
  w.journals.push({ id: "J7", uuid: "JournalEntry.J7", name: "GM's own", flags: {}, pages: [], ownership: { default: 0 } });
  const r = await w.applier.apply({ id: "c1", kind: "show_journal", payload: body({ document_id: "J7" }) });
  assert.equal(r.ok, false);
  assert.equal(r.frame.error_code, "not_allowed");
  assert.deepEqual(w.journals[0].ownership, { default: 0 });
});

test("a command applied twice does not make or show a second journal", async () => {
  const w = world();
  await w.applier.apply({ id: "c1", kind: "show_journal", payload: body() });
  const again = await w.applier.apply({ id: "c1", kind: "show_journal", payload: body() });
  assert.equal(again.frame.result.duplicate, true);
  assert.equal(w.journals.length, 1);
  assert.equal(w.shown.length, 1);
});

test("ownership the server may not give is refused: owner level, other keys, bad user ids", () => {
  const bad = (own) => () => checkShowDocument(doc(own));
  assert.throws(bad({ default: 3, users: {} }), /ownership/);
  assert.throws(bad({ default: 0, users: { u1: 3 } }), /ownership/);
  assert.throws(bad({ default: 0, users: { "../x": 2 } }), /ownership/);
  assert.throws(bad({ default: 0, extra: 1 }), /ownership/);
  assert.deepEqual(checkShowDocument(doc({ default: 2 })).users, {});
});

test("ownershipPatch is the whole field: observers no longer named go, owners stay", () => {
  assert.deepEqual(ownershipPatch({ default: 0, a: 2, b: 2 }, { default: 0, users: { a: 2 } }), { default: 0, a: 2 });
  assert.deepEqual(ownershipPatch({ default: 2, GM: 3 }, { default: 0, users: {} }), { GM: 3, default: 0 });
});

test("taking back a handout the GM's Foundry user owns hides it and keeps the GM's ownership", async () => {
  const w = world();
  await w.applier.apply({ id: "c1", kind: "show_journal", payload: body() });
  w.journals[0].ownership.GM = 3;
  const r = await w.applier.apply({
    id: "c2",
    kind: "show_journal",
    payload: body({ document_id: "J1", document: { ...doc({ default: 0, users: {} }), html: "" }, show: false, revoke: true }),
  });
  assert.equal(r.ok, true);
  assert.deepEqual(w.journals[0].ownership, { GM: 3, default: 0 });
  assert.equal(w.lastOptions.recursive, false);
});

test("an unknown player list or a world that cannot show is refused", async () => {
  const w = world();
  const r = await w.applier.apply({ id: "c1", kind: "show_journal", payload: body({ show_users: ["bad id"] }) });
  assert.equal(r.ok, false);
});

test("a handout made but not shown is shown when it is sent again, and then never twice (#1776)", async () => {
  for (const second of [false, true]) {
    const w = world();
    if (second) await w.applier.apply({ id: "c0", kind: "show_journal", payload: body() }); // so c1 is an update
    w.shown.length = 0;
    w.failShow = true;
    const lost = await w.applier.apply({ id: "c1", kind: "show_journal", payload: body() });
    assert.equal(lost.ok, false);
    w.failShow = false;
    const again = await w.applier.apply({ id: "c1", kind: "show_journal", payload: body() });
    assert.equal(again.ok, true);
    assert.equal(w.shown.length, 1);
    await w.applier.apply({ id: "c1", kind: "show_journal", payload: body() });
    assert.equal(w.shown.length, 1);
    assert.equal(w.journals.length, 1);
    assert.equal(w.journals[0].flags["quest-board"].link, "L1");
  }
});

test("a page the GM wrote in a handout's journal is never written over (#1776)", async () => {
  const w = world();
  await w.applier.apply({ id: "c1", kind: "show_journal", payload: body() });
  const mine = { name: "My notes", flags: {}, text: { content: "keep me" }, update: async (p) => Object.assign(mine, p) };
  w.journals[0].pages = [mine];
  const r = await w.applier.apply({ id: "c2", kind: "show_journal", payload: body() });
  assert.equal(r.ok, true);
  assert.equal(mine.name, "My notes");
  assert.equal(mine.text.content, "keep me");
  assert.equal(w.added.length, 1);
  assert.equal(w.added[0].name, "The warrant");
});

test("a handout made before the page flag is found by its old name", async () => {
  const w = world();
  await w.applier.apply({ id: "c1", kind: "show_journal", payload: body() });
  delete w.journals[0].pages[0].flags;
  const renamed = body({ document: { ...doc({ default: 2, users: {} }), name: "The second warrant" } });
  await w.applier.apply({ id: "c2", kind: "show_journal", payload: renamed });
  assert.equal(w.journals[0].pages.length, 1);
  assert.equal(w.journals[0].pages[0].name, "The second warrant");
  assert.equal(w.added.length, 0);
});
