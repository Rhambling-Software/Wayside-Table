import { test } from "node:test";
import assert from "node:assert/strict";
import { createApplier } from "../scripts/apply.js";

function world(types = ["base", "npc", "character"]) {
  const w = { actors: [], journals: [], folders: 0, n: 0, jn: 0, creates: [], jcreates: [], types };
  const fakeJournal = (data) => {
    const j = {
      id: `J${++w.jn}`, uuid: `JournalEntry.J${w.jn}`, ...data,
      pages: { contents: (data.pages ?? []).map((p) => ({ ...p, update: async (patch) => { w.pageUpdates.push(patch); } })) },
    };
    return j;
  };
  w.pageUpdates = [];
  w.jupdates = [];
  w.deps = {
    actors: () => w.actors,
    getActor: (id) => w.actors.find((a) => a.id === id) ?? null,
    createActor: async (data) => {
      const a = { id: `A${++w.n}`, uuid: `Actor.A${w.n}`, ...data };
      w.creates.push(data);
      w.actors.push(a);
      return a;
    },
    updateActor: async (actor, patch) => {
      for (const [k, v] of Object.entries(patch)) {
        if (k.startsWith("flags.quest-board.")) actor.flags["quest-board"][k.split(".").pop()] = v;
        else actor[k] = v;
      }
      return actor;
    },
    fromCompendium: async () => null,
    log: { debug: () => {} },
    actorTypes: () => w.types,
    journals: () => w.journals,
    fromUuid: async (uuid) => w.journals.find((j) => j.uuid === uuid) ?? null,
    createJournal: async (data) => { const j = fakeJournal(data); w.jcreates.push(data); w.journals.push(j); return j; },
    updateJournal: async (j, patch) => { w.jupdates.push(patch); Object.assign(j, patch); return j; },
    journalFolder: async () => { w.folders++; return "FOLDER1"; },
  };
  w.applier = createApplier(w.deps);
  return w;
}

const gdoc = (over = {}) => ({
  name: "Aldous", type: "@npc", journal: { title: "Aldous", html: "<p>Hi</p>" },
  flags: { "quest-board": { link: "L1" } }, ...over,
});
const create = (id = "c1", document = gdoc()) => ({ id, kind: "create_actor", payload: { document, compendium: null } });
const update = (id, documentId, document = gdoc()) => ({ id, kind: "update_actor", payload: { document_id: documentId, document } });

test("@npc becomes npc when the world has it", async () => {
  const w = world(["base", "character", "npc"]);
  const r = await w.applier.apply(create());
  assert.equal(r.ok, true);
  assert.equal(w.creates[0].type, "npc");
});

test("@npc becomes the first non-base type otherwise", async () => {
  const w = world(["base", "monster", "hero"]);
  const r = await w.applier.apply(create());
  assert.equal(r.ok, true);
  assert.equal(w.creates[0].type, "monster");
});

test("@npc with only base is refused, and nothing is made", async () => {
  const w = world(["base"]);
  const r = await w.applier.apply(create());
  assert.equal(r.ok, false);
  assert.equal(r.frame.error_code, "not_allowed");
  assert.equal(w.creates.length + w.jcreates.length, 0);
});

test("@npc with system is refused invalid", async () => {
  const w = world();
  const r = await w.applier.apply(create("c1", gdoc({ system: { x: 1 } })));
  assert.equal(r.frame.error_code, "invalid");
  assert.equal(w.creates.length, 0);
});

test("a plain npc document still works and gets no journal", async () => {
  const w = world();
  const r = await w.applier.apply(create("c1", gdoc({ type: "npc", journal: undefined, system: { x: 1 } })));
  assert.equal(r.ok, true);
  assert.equal(w.jcreates.length, 0);
});

test("journal validation", async () => {
  const bad = [
    "str",
    [],
    { title: "", html: "x" },
    { title: "x".repeat(201), html: "x" },
    { title: 5, html: "x" },
    { title: "t", html: 5 },
    { title: "t" },
    { title: "t", html: "x".repeat(200 * 1024 + 1) },
  ];
  for (const journal of bad) {
    const w = world();
    const r = await w.applier.apply(create("c1", gdoc({ journal })));
    assert.equal(r.frame.error_code, "invalid", JSON.stringify(journal).slice(0, 40));
    assert.equal(w.creates.length + w.jcreates.length, 0);
  }
  const w = world();
  const ok = await w.applier.apply(create("c1", gdoc({ journal: { title: "x".repeat(200), html: "x".repeat(200 * 1024) } })));
  assert.equal(ok.ok, true);
});

test("create makes a GM-only flagged journal in the folder, then the actor with its uuid", async () => {
  const w = world();
  const r = await w.applier.apply(create());
  assert.equal(r.ok, true);
  const j = w.jcreates[0];
  assert.equal(j.name, "Aldous");
  assert.deepEqual(j.ownership, { default: 0 });
  assert.equal(j.folder, "FOLDER1");
  assert.equal(j.pages.length, 1);
  assert.equal(j.pages[0].name, "Wayside Table");
  assert.equal(j.pages[0].text.content, "<p>Hi</p>");
  assert.deepEqual(j.flags["quest-board"], { link: "L1", command: "c1" });
  assert.equal(w.creates[0].flags["quest-board"].journal, "JournalEntry.J1");
  assert.equal(w.creates[0].flags["quest-board"].command, "c1");
  assert.equal(w.creates[0].folder, undefined);
  assert.equal(r.result.created, true);
});

test("html goes through cleanHtml when the core offers it", async () => {
  const w = world();
  w.applier = createApplier({ ...w.deps, cleanHtml: (h) => h.toUpperCase() });
  await w.applier.apply(create());
  assert.equal(w.jcreates[0].pages[0].text.content, "<P>HI</P>");
});

test("a retry after the journal was made but the actor wasn't reuses the journal", async () => {
  const w = world();
  let fail = true;
  const real = w.deps.createActor;
  w.deps.createActor = async (d) => { if (fail) { fail = false; throw new Error("boom"); } return real(d); };
  w.applier = createApplier(w.deps);
  const first = await w.applier.apply(create());
  assert.equal(first.ok, false);
  assert.equal(w.journals.length, 1);
  const second = await w.applier.apply(create());
  assert.equal(second.ok, true);
  assert.equal(w.journals.length, 1);
  assert.equal(w.creates.length, 1);
  assert.equal(w.creates[0].flags["quest-board"].journal, "JournalEntry.J1");
});

test("update rewrites the linked journal's page and name", async () => {
  const w = world();
  await w.applier.apply(create());
  const r = await w.applier.apply(update("c2", "A1", gdoc({ name: "Aldous II", journal: { title: "Aldous II", html: "<p>New</p>" } })));
  assert.equal(r.ok, true);
  assert.equal(w.jcreates.length, 1);
  assert.deepEqual(w.pageUpdates, [{ "text.content": "<p>New</p>" }]);
  assert.equal(w.jupdates[0].name, "Aldous II");
  assert.equal(w.actors[0].name, "Aldous II");
});

test("update recreates a journal that is gone and relinks the actor", async () => {
  const w = world();
  await w.applier.apply(create());
  w.journals.length = 0;
  const r = await w.applier.apply(update("c2", "A1"));
  assert.equal(r.ok, true);
  assert.equal(w.jcreates.length, 2);
  assert.equal(w.jcreates[1].flags["quest-board"].command, "c2");
  assert.equal(w.actors[0].flags["quest-board"].journal, "JournalEntry.J2");
});

test("a journal without our link flag is never touched", async () => {
  const w = world();
  await w.applier.apply(create());
  delete w.journals[0].flags["quest-board"].link;
  const r = await w.applier.apply(update("c2", "A1", gdoc({ journal: { title: "T", html: "<p>New</p>" } })));
  assert.equal(r.ok, true);
  assert.equal(w.jupdates.length, 0);
  assert.equal(w.pageUpdates.length, 0);
  assert.equal(w.jcreates.length, 1);
});

test("a journal is refused when the deps are missing", async () => {
  const w = world();
  const { createJournal, ...rest } = w.deps; // eslint-disable-line no-unused-vars
  const r = await createApplier(rest).apply(create());
  assert.equal(r.frame.error_code, "not_allowed");
  assert.equal(w.creates.length, 0);
});
