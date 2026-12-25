import { test } from "node:test";
import assert from "node:assert/strict";
import { createCharacterApplier } from "../scripts/sheets.js";
import { createApplier } from "../scripts/apply.js";
import { checkSpec, pick, classifyChange } from "../scripts/character.js";
import { checkSystemHH, checkSection, stripRelationships, withRelationships } from "../scripts/sheetsHoneyHeist.js";

const getProperty = (doc, path) => path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), doc);
const setDeep = (o, path, v) => { const k = path.split("."); let n = o; k.slice(0, -1).forEach((x) => { n = n[x] ??= {}; }); n[k.at(-1)] = v; };
let seq = 0;

function world() {
  const actors = [];
  const log = [];
  const characters = createCharacterApplier({
    actors: () => actors,
    getActor: (id) => actors.find((a) => a.id === id) ?? null,
    createActor: async (data) => {
      log.push(["createActor", data]);
      const a = { id: `H${++seq}`, ...structuredClone(data), flags: data.flags ?? {} };
      actors.push(a);
      return a;
    },
    updateActor: async (a, patch) => { log.push(["update", patch]); for (const [k, v] of Object.entries(patch)) setDeep(a, k, v); },
    fromCompendium: async () => null,
    actorItems: () => [],
    readBuild: (a) => ({ actor: { name: a.name } }),
    getProperty,
  });
  return { actors, log, characters };
}

const SECTION = "<h2>Relationships</h2><ul><li><strong>Ursula</strong>: Sibling rival</li></ul>";
const payload = (over = {}) => ({
  system: "honeyheist",
  document: {
    name: "Boris Pawlowski",
    type: "character",
    system: {
      stats: { bear: 4, criminal: 2 },
      descriptor: "washed-up",
      "bear-type": "honey-badger",
      role: "muscle",
      hat: "roll-twice",
      hat2a: "fez",
      hat2b: "crown",
      disguise: { colour: 1, top: 6, pattern: 3, bottom: 5, accessory: 0 },
    },
    flags: { "quest-board": { link: "L1" } },
  },
  biography: { relationships: SECTION },
  read: { paths: [{ path: "name" }], item_paths: [], item_types: [] },
  ...over,
});

test("a send makes a character with the system's keys and numbers", async () => {
  const { actors, characters } = world();
  const out = await characters.run("cmd1", "create_character", payload());
  const a = actors[0];
  assert.equal(out.created, true);
  assert.equal(a.type, "character");
  assert.equal(a.system.stats.bear, 4);
  assert.equal(a.system.stats.criminal, 2);
  assert.equal(a["system"]["bear-type"], "honey-badger");
  assert.equal(a.system.hat, "roll-twice");
  assert.equal(a.system.disguise.top, 6);
  assert.equal(a.system.biography, SECTION);
  assert.deepEqual(out.build, { actor: { name: "Boris Pawlowski" } });
  assert.deepEqual(out.missing, []);
});

test("the same command twice makes one actor", async () => {
  const { actors, characters } = world();
  await characters.run("cmd1", "create_character", payload());
  const again = await characters.run("cmd1", "create_character", payload());
  assert.equal(again.duplicate, true);
  assert.equal(actors.length, 1);
  // A new send that finds the actor by its link brings it up to date (#1766).
  const next = payload();
  next.document.system.role = "driver";
  const sent = await characters.run("cmd2", "create_character", next);
  assert.equal(sent.duplicate, true);
  assert.equal(actors.length, 1);
  assert.equal(actors[0].system.role, "driver");
});

test("an update leaves the GM's biography and replaces only the section", async () => {
  const { actors, characters } = world();
  await characters.run("cmd1", "create_character", payload());
  const a = actors[0];
  a.system.biography = `<p>Boris was a getaway driver.</p>${SECTION}`;
  const next = "<h2>Relationships</h2><ul><li><strong>Ursula</strong>: Cousin</li></ul>";
  await characters.run("cmd2", "update_character", payload({ document_id: a.id, biography: { relationships: next } }));
  assert.equal(a.system.biography, `<p>Boris was a getaway driver.</p>${next}`);
});

test("an update with no relationships takes the section away and keeps the rest", async () => {
  const { actors, characters } = world();
  await characters.run("cmd1", "create_character", payload());
  const a = actors[0];
  a.system.biography = `<p>Own text.</p>${SECTION}`;
  await characters.run("cmd2", "update_character", payload({ document_id: a.id, biography: { relationships: "" } }));
  assert.equal(a.system.biography, "<p>Own text.</p>");
});

test("an unchanged biography is not written again", async () => {
  const { actors, log, characters } = world();
  await characters.run("cmd1", "create_character", payload());
  const a = actors[0];
  a.system.biography = `<p>Own text.</p>${SECTION}`;
  log.length = 0;
  await characters.run("cmd2", "update_character", payload({ document_id: a.id }));
  assert.ok(!("system.biography" in log[0][1]));
});

test("a character Wayside Table did not make is refused unless adopted", async () => {
  const { actors, characters } = world();
  actors.push({ id: "H900", type: "character", name: "Mine", flags: {}, system: { biography: "<p>x</p>" } });
  await assert.rejects(characters.run("c", "update_character", payload({ document_id: "H900" })), /Wayside Table didn't make that/);
  await characters.run("c", "update_character", payload({ document_id: "H900", adopt: true }));
  assert.equal(actors[0].flags["quest-board"].link, "L1");
  assert.equal(actors[0].system.biography, `<p>x</p>${SECTION}`);
});

test("a path or value off the list is refused", () => {
  assert.throws(() => checkSystemHH({ stats: { bear: 7 } }), /malformed/);
  assert.throws(() => checkSystemHH({ hat2a: "roll-twice" }), /malformed/);
  assert.throws(() => checkSystemHH({ role: "wizard" }), /malformed/);
  assert.throws(() => checkSystemHH({ disguise: { top: 0.5 } }), /malformed/);
  assert.throws(() => checkSystemHH({ attributes: { hp: { value: 1 } } }), /Wayside Table can't write/);
  assert.throws(() => checkSystemHH({ biography: "<p>x</p>" }), /Wayside Table can't write/);
  assert.deepEqual(checkSystemHH({ hat: "", disguise: { top: 0 } }), { "system.hat": "", "system.disguise.top": 0 });
});

test("the biography section may hold only the four tags the server writes", () => {
  assert.equal(checkSection({ relationships: SECTION }), SECTION);
  assert.equal(checkSection({ relationships: "" }), "");
  assert.equal(checkSection(undefined), null);
  assert.throws(() => checkSection({ relationships: "<h2>Relationships</h2><script>x</script>" }), /malformed/);
  assert.throws(() => checkSection({ relationships: "<img src=x onerror=y>" }), /malformed/);
  assert.throws(() => checkSection({ relationships: 5 }), /malformed/);
});

test("stripping the section is the inverse of appending it", () => {
  const own = "<p>Own text.</p>";
  assert.equal(stripRelationships(withRelationships(own, SECTION)), own);
  assert.equal(stripRelationships(own), own);
  assert.equal(withRelationships(undefined, SECTION), SECTION);
  assert.equal(withRelationships(`${own}\n${SECTION}`, ""), own);
  // The heading's level and case don't matter.
  assert.equal(stripRelationships(`${own}<H3 class="x"> relationships </H3><p>x</p>`), own);
});

test("a read path may ask for a longer cut of one text, up to a cap", () => {
  const spec = checkSpec({ paths: [{ path: "system.biography", max: 8000 }, { path: "name", max: 99999 }], item_paths: [], item_types: [] });
  assert.equal(spec.paths[0].max, 8000);
  assert.equal(spec.paths[1].max, undefined);
  const doc = { system: { biography: "x".repeat(500) }, name: "y".repeat(500) };
  const out = pick(doc, spec.paths, getProperty);
  assert.equal(out.system.biography.length, 500);
  assert.equal(out.name.length, 200);
});

test("a change to a Honey Heist actor's own keys is a build change", () => {
  for (const system of [{ stats: { bear: 2 } }, { "bear-type": "sun" }, { hat: "fez" }, { disguise: { top: 2 } }, { biography: "x" }]) {
    assert.deepEqual(classifyChange({ system }), { play: false, build: true });
  }
});

test("an NPC is made as a character only where the world has no npc type", async () => {
  const made = [];
  const deps = (types) => ({
    actors: () => [],
    getActor: () => null,
    createActor: async (d) => { made.push(d); return { id: "A1", uuid: "Actor.A1", ...d }; },
    updateActor: async (a) => a,
    fromCompendium: async () => null,
    log: { debug: () => {} },
    actorTypes: () => types,
  });
  const doc = { name: "Warden", type: "character", system: { stats: { bear: 2, criminal: 4 } }, flags: { "quest-board": { link: "L9" } } };
  const frame = { id: "n1", kind: "create_actor", payload: { document: doc, compendium: null } };
  const ok = await createApplier(deps(["base", "character"])).apply(frame);
  assert.equal(ok.ok, true);
  assert.equal(made[0].type, "character");
  assert.equal(made[0].system.stats.bear, 2);
  made.length = 0;
  const no = await createApplier(deps(["base", "character", "npc"])).apply({ ...frame, id: "n2" });
  assert.equal(no.ok, false);
  assert.equal(no.frame.error_code, "not_allowed");
  assert.equal(made.length, 0);
});

test("a record of coins and loot alone doesn't make an actor Wayside Table's (#1769)", async () => {
  const { actors, characters } = world();
  actors.push({ id: "H900", type: "character", name: "Mine", flags: { "quest-board": { ledger: ["x"] } }, system: { biography: "" } });
  await assert.rejects(characters.run("c", "update_character", payload({ document_id: "H900" })), /Wayside Table didn't make that/);
});
