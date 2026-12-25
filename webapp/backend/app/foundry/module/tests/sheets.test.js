import { test } from "node:test";
import assert from "node:assert/strict";
import { createApplier } from "../scripts/apply.js";
import { baseName, createCharacterApplier, checkSystem, checkItem } from "../scripts/sheets.js";
import { createCharacters } from "../scripts/character.js";

const getProperty = (doc, path) => path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), doc);
let seq = 0;
const setDeep = (o, path, v) => { const k = path.split("."); let n = o; k.slice(0, -1).forEach((x) => { n = n[x] ??= {}; }); n[k.at(-1)] = v; };

/** A fake world: actors with embedded items, and a compendium. */
function world({ compendium = {}, packs = {}, hooks = {} } = {}) {
  const actors = [];
  const log = [];
  const makeActor = (data) => {
    const a = { id: `A${++seq}`, type: data.type, name: data.name, flags: data.flags ?? {}, system: data.system ?? {}, items: [] };
    actors.push(a);
    a.update = async (patch) => { log.push(["update", patch]); for (const [k, v] of Object.entries(patch)) setDeep(a, k, v); };
    return a;
  };
  const characters = createCharacterApplier({
    isHolder: () => hooks.holder !== false,
    actors: () => actors,
    getActor: (id) => actors.find((a) => a.id === id) ?? null,
    createActor: async (data) => { log.push(["createActor", data]); return hooks.veto ? undefined : makeActor(data); },
    updateActor: (a, patch) => a.update(patch),
    fromCompendium: async (pack, id) => compendium[`${pack}.${id}`] ?? null,
    actorItems: (a) => a.items,
    createItems: async (a, list) => (await hooks.beforeItems?.(), log.push(["createCall", list.length]), list).map((d) => { const it = { id: `I${++seq}`, ...structuredClone(d), parent: a }; a.items.push(it); log.push(["createItem", d.name]); return it; }),
    updateItem: async (it, patch) => { log.push(["updateItem", it.name, patch]); for (const [k, v] of Object.entries(patch)) setDeep(it, k, v); },
    deleteItems: async (a, ids) => { log.push(["deleteItems", ids]); a.items = a.items.filter((i) => !ids.includes(i.id)); },
    readBuild: (a, spec) => ({ actor: { name: a.name, spec: Boolean(spec) } }),
    origin: "https://qb.example",
    getProperty,
    onBuilding: (name) => log.push(["building", name]),
    answerPrompts: (names) => { log.push(["answering", names]); return () => log.push(["stopped"]); },
    findInPack: async (pack, name, opts = {}) => {
      const index = packs[pack] ?? {};
      const want = name.toLowerCase();
      if (index[want]) return index[want];
      if (opts.prefix) for (const [k, v] of Object.entries(index)) if (k.startsWith(`${want} `)) return v;
      return null;
    },
  });
  const applier = createApplier({
    characters, actors: () => actors, getActor: (id) => actors.find((a) => a.id === id) ?? null,
    createActor: async () => { throw new Error("npc path"); }, updateActor: (a, p) => a.update(p), fromCompendium: async () => null, log: { debug() {} },
  });
  return { actors, log, applier, makeActor };
}

const doc = (extra = {}) => ({ name: "Seelah", type: "character", flags: { "quest-board": { link: "L1" } }, system: { details: { level: { value: 5 } }, build: { attributes: { manual: true } }, abilities: { str: { mod: 4 } }, skills: { athletics: { rank: 2 } } }, ...extra });
const feat = { row: "r1", type: "feat", name: "Toughness", compendium: { pack: "pf2e.feats-srd", id: "AmP0qu7c5dlBSath" }, system: { location: "general-3" } };
const COMP = { "pf2e.feats-srd.AmP0qu7c5dlBSath": { _id: "x", name: "Toughness", type: "feat", system: { slug: "toughness", description: { value: "text" } }, ownership: { default: 3 }, folder: "f", sort: 5, _stats: {} } };
const frame = (kind, payload, id = "c1") => ({ id, kind, payload });

test("create_character makes the actor, its items from the compendium, and the starting play state", async () => {
  const w = world({ compendium: COMP });
  const out = await w.applier.apply(frame("create_character", { document: doc(), items: [feat], keep: ["r1"], read: { paths: [{ path: "name" }], item_paths: [], item_types: [] }, play_init: { hero: 1, focus: 0, full_hp: true } }));
  assert.equal(out.ok, true, out.error);
  assert.equal(out.result.created, true);
  assert.equal(out.result.items.created, 1);
  const actor = w.actors[0];
  assert.equal(actor.type, "character");
  assert.equal(actor.flags["quest-board"].command, "c1");
  assert.equal(actor.system.abilities.str.mod, 4);
  const item = actor.items[0];
  assert.equal(item.flags["quest-board"].row, "r1");
  assert.equal(item.system.location, "general-3");
  assert.equal(item._id, undefined);
  assert.equal(item.ownership, undefined); // dropped from the compendium copy
  assert.equal(actor.system.resources.heroPoints.value, 1);
  assert.equal(out.result.build.actor.name, "Seelah");
});

test("applied once: the same command, or the same link, makes no second actor", async () => {
  const w = world({ compendium: COMP });
  await w.applier.apply(frame("create_character", { document: doc(), items: [] }));
  const again = await w.applier.apply(frame("create_character", { document: doc(), items: [] }, "c2"));
  assert.equal(again.result.duplicate, true);
  assert.equal(w.actors.length, 1);
});

const CREATE = { document: doc(), items: [feat], keep: ["r1"], play_init: { hero: 1 } };

for (const [how, id] of [["the same command again", "c1"], ["a new send", "c2"]]) {
  test(`a character left half-made is finished by ${how} (#1766)`, async () => {
    const hooks = { beforeItems: () => { throw new Error("socket lost"); } };
    const w = world({ compendium: COMP, hooks });
    const first = await w.applier.apply(frame("create_character", CREATE));
    assert.equal(first.ok, false);
    assert.equal(w.actors[0].items.length, 0);
    hooks.beforeItems = undefined;
    const second = await w.applier.apply(frame("create_character", CREATE, id));
    assert.equal(second.ok, true, second.error);
    assert.equal(w.actors.length, 1);
    assert.equal(w.actors[0].items.length, 1);
    assert.equal(second.result.items.created, 1);
    assert.equal(w.actors[0].system.resources.heroPoints.value, 1);
    assert.equal(w.actors[0].flags["quest-board"].building, false);
  });
}

test("a create for a character already finished never sets its play state again (#1766)", async () => {
  const w = world({ compendium: COMP });
  await w.applier.apply(frame("create_character", CREATE));
  w.actors[0].system.resources.heroPoints.value = 3;
  const again = await w.applier.apply(frame("create_character", CREATE, "c2"));
  assert.equal(again.ok, true, again.error);
  assert.equal(w.actors[0].items.length, 1);
  assert.equal(w.actors[0].system.resources.heroPoints.value, 3);
});

test("an update finishes a half-made character without touching its play state (#1766)", async () => {
  const w = world({ compendium: COMP });
  const actor = w.makeActor({ type: "character", name: "Seelah", flags: { "quest-board": { link: "L1", building: true } }, system: { resources: { heroPoints: { value: 2 } } } });
  const out = await w.applier.apply(frame("update_character", { ...CREATE, document_id: actor.id }));
  assert.equal(out.ok, true, out.error);
  assert.equal(actor.items.length, 1);
  assert.equal(actor.flags["quest-board"].building, false);
  assert.equal(actor.system.resources.heroPoints.value, 2);
});

test("spells already made still go in their slots when a half-made character is finished (#1766)", async () => {
  const w = world({ compendium: { "pf2e.spells-srd.S1": { name: "Daze", type: "spell", system: { slug: "daze" } } } });
  const spell = { row: "s1", type: "spell", name: "Daze", compendium: { pack: "pf2e.spells-srd", id: "S1" }, entry: "main", rank: 1, prepared: true };
  const payload = { document: doc(), items: [spell], keep: ["s1"], spellcasting: { tradition: "occult", prepared: "prepared", ability: "int", proficiency: 1, name: "Occult Spells", slots: { slot1: { max: 3 } } } };
  await w.applier.apply(frame("create_character", payload));
  const entry = w.actors[0].items.find((i) => i.type === "spellcastingEntry");
  const made = w.actors[0].items.find((i) => i.type === "spell");
  entry.system.slots.slot1.prepared = [];
  w.actors[0].flags["quest-board"].building = true;
  const out = await w.applier.apply(frame("create_character", payload, "c2"));
  assert.equal(out.ok, true, out.error);
  assert.equal(w.actors[0].items.length, 2);
  assert.deepEqual(entry.system.slots.slot1.prepared, [{ id: made.id }]);
});

test("a browser that lost the link stops writing and answers nothing (#1766)", async () => {
  const hooks = {};
  const w = world({ compendium: COMP, hooks });
  hooks.beforeItems = () => { hooks.holder = false; };
  assert.equal(await w.applier.apply(frame("create_character", CREATE)), null);
  assert.equal(w.actors[0].flags["quest-board"].building, true);
  assert.equal(w.actors[0].system.resources, undefined);
});

test("a command sent again while its first run stops is carried on (#1766)", async () => {
  const hooks = {};
  const w = world({ compendium: COMP, hooks });
  let again;
  hooks.beforeItems = () => {
    hooks.beforeItems = undefined;
    // The link goes: the next write is refused. Then it comes back.
    let asked = 0;
    Object.defineProperty(hooks, "holder", { get: () => (asked += 1) > 1 });
    again = w.applier.apply(frame("create_character", CREATE));
  };
  const out = await w.applier.apply(frame("create_character", CREATE));
  assert.equal(await again, null);
  assert.equal(out?.ok, true);
  assert.equal(w.actors.length, 1);
  assert.equal(w.actors[0].items.length, 1);
  assert.equal(w.actors[0].flags["quest-board"].building, false);
});

test("a create Foundry turned down says so (#1766)", async () => {
  const w = world({ compendium: COMP, hooks: { veto: true } });
  const out = await w.applier.apply(frame("create_character", CREATE));
  assert.equal(out.frame.error_code, "foundry_error");
  assert.equal(out.frame.error, "Foundry didn't create the actor.");
});

test("an item with no compendium entry in this world is skipped, not made hollow", async () => {
  const w = world({ compendium: {} });
  const out = await w.applier.apply(frame("create_character", { document: doc(), items: [feat] }));
  assert.equal(out.result.items.skipped, 1);
  assert.equal(w.actors[0].items.length, 0);
});

test("a spellcasting entry holds its spells, and prepared ones go in their slot", async () => {
  const comp = { "pf2e.spells-srd.S1": { name: "Daze", type: "spell", system: { slug: "daze" } } };
  const w = world({ compendium: comp });
  const spell = { row: "s1", type: "spell", name: "Daze", compendium: { pack: "pf2e.spells-srd", id: "S1" }, entry: "main", rank: 1, prepared: true };
  const out = await w.applier.apply(frame("create_character", { document: doc(), items: [spell], keep: ["s1"], spellcasting: { tradition: "occult", prepared: "prepared", ability: "int", proficiency: 1, name: "Occult Spells", slots: { slot1: { max: 3 } } } }));
  assert.equal(out.ok, true, out.error);
  const entry = w.actors[0].items.find((i) => i.type === "spellcastingEntry");
  assert.equal(entry.system.slots.slot1.max, 3);
  const made = w.actors[0].items.find((i) => i.type === "spell");
  assert.equal(made.system.location.value, entry.id);
  assert.deepEqual(entry.system.slots.slot1.prepared, [{ id: made.id }]);
});

test("update_character writes only the build paths, and never play state", async () => {
  const w = world();
  const actor = w.makeActor({ type: "character", name: "Old", flags: { "quest-board": { link: "L1" } }, system: { build: { attributes: { manual: true } }, attributes: { hp: { value: 12 } }, resources: { heroPoints: { value: 2 } } } });
  const out = await w.applier.apply(frame("update_character", { document_id: actor.id, document: doc(), items: [], keep: [] }));
  assert.equal(out.ok, true, out.error);
  assert.equal(actor.name, "Seelah");
  assert.equal(actor.system.details.level.value, 5);
  assert.equal(actor.system.attributes.hp.value, 12);
  assert.equal(actor.system.resources.heroPoints.value, 2);
});

test("a play path in an update is refused, not applied", async () => {
  const w = world();
  const actor = w.makeActor({ type: "character", name: "A", flags: { "quest-board": { link: "L1" } } });
  const bad = doc({ system: { attributes: { hp: { value: 99 } } } });
  const out = await w.applier.apply(frame("update_character", { document_id: actor.id, document: bad, items: [] }));
  assert.equal(out.ok, false);
  assert.equal(out.frame.error_code, "not_allowed");
  assert.equal(actor.system.attributes, undefined);
});

test("abilities are only written to an actor in manual mode", async () => {
  const w = world();
  const actor = w.makeActor({ type: "character", name: "Built", flags: { "quest-board": { link: "L1" } }, system: {} });
  const out = await w.applier.apply(frame("update_character", { document_id: actor.id, document: doc({ system: { abilities: { str: { mod: 4 } }, details: { level: { value: 6 } } } }), items: [] }));
  assert.equal(out.ok, true, out.error);
  assert.equal(actor.system.abilities, undefined);
  assert.equal(actor.system.details.level.value, 6);
});

test("an actor Wayside Table did not make is refused without adopt, and taken with it (type character only)", async () => {
  const w = world();
  const theirs = w.makeActor({ type: "character", name: "Theirs", flags: {}, system: {} });
  const refused = await w.applier.apply(frame("update_character", { document_id: theirs.id, document: doc(), items: [] }));
  assert.equal(refused.frame.error_code, "not_allowed");
  const adopted = await w.applier.apply(frame("update_character", { document_id: theirs.id, adopt: true, document: doc(), items: [] }, "c2"));
  assert.equal(adopted.ok, true, adopted.error);
  assert.equal(theirs.flags["quest-board"].link, "L1");
  const npc = w.makeActor({ type: "npc", name: "Npc", flags: {}, system: {} });
  const npcOut = await w.applier.apply(frame("update_character", { document_id: npc.id, adopt: true, document: doc(), items: [] }, "c3"));
  assert.equal(npcOut.frame.error_code, "not_allowed");
});

test("an update removes only items it made whose row left the sheet, and leaves the rest", async () => {
  const w = world({ compendium: COMP });
  const actor = w.makeActor({ type: "character", name: "A", flags: { "quest-board": { link: "L1" } }, system: {} });
  actor.items.push({ id: "mine", type: "feat", name: "Old", flags: { "quest-board": { row: "gone" } }, system: {}, parent: actor });
  actor.items.push({ id: "foundry", type: "feat", name: "Added in Foundry", flags: {}, system: {}, parent: actor });
  actor.items.push({ id: "cond", type: "condition", name: "Frightened", flags: {}, system: {}, parent: actor });
  const out = await w.applier.apply(frame("update_character", { document_id: actor.id, document: doc(), items: [feat], keep: ["r1"] }));
  assert.equal(out.result.items.deleted, 1);
  assert.deepEqual(actor.items.map((i) => i.id).filter((id) => id === "mine" || id === "foundry" || id === "cond").sort(), ["cond", "foundry"]);
});

test("a consumable already there is left alone: its count is Foundry's", async () => {
  const w = world();
  const actor = w.makeActor({ type: "character", name: "A", flags: { "quest-board": { link: "L1" } }, system: {} });
  actor.items.push({ id: "p", type: "consumable", name: "Potion", flags: { "quest-board": { row: "r9" } }, system: { quantity: 1 }, parent: actor });
  const potion = { row: "r9", type: "consumable", name: "Potion", compendium: { pack: "pf2e.equipment-srd", id: "P" }, system: { quantity: 5 } };
  await w.applier.apply(frame("update_character", { document_id: actor.id, document: doc(), items: [potion], keep: ["r9"] }));
  assert.equal(actor.items[0].system.quantity, 1);
});

test("a matching unflagged item is updated but not stamped, and is never deleted", async () => {
  const w = world({ compendium: COMP });
  const actor = w.makeActor({ type: "character", name: "A", flags: { "quest-board": { link: "L1" } }, system: {} });
  actor.items.push({ id: "t", type: "feat", name: "Toughness", flags: {}, _stats: { compendiumSource: "Compendium.pf2e.feats-srd.Item.AmP0qu7c5dlBSath" }, system: { location: "general-1" }, parent: actor });
  await w.applier.apply(frame("update_character", { document_id: actor.id, document: doc(), items: [feat], keep: ["r1"] }));
  assert.equal(actor.items[0].system.location, "general-3");
  assert.equal(actor.items[0].flags["quest-board"], undefined);
  await w.applier.apply(frame("update_character", { document_id: actor.id, document: doc(), items: [], keep: [] }, "c2"));
  assert.equal(actor.items.length, 1);
});

test("a second class is not stacked beside the first", async () => {
  const comp = { "pf2e.classes.C2": { name: "Witch", type: "class", system: {} } };
  const w = world({ compendium: comp });
  const actor = w.makeActor({ type: "character", name: "A", flags: { "quest-board": { link: "L1" } }, system: {} });
  actor.items.push({ id: "c", type: "class", name: "Champion", flags: {}, system: {}, parent: actor });
  const cls = { row: "single:class", type: "class", name: "Witch", compendium: { pack: "pf2e.classes", id: "C2" } };
  const out = await w.applier.apply(frame("update_character", { document_id: actor.id, document: doc(), items: [cls], keep: [] }));
  assert.equal(out.result.items.skipped, 1);
  assert.equal(actor.items.filter((i) => i.type === "class").length, 1);
});

test("set_play writes hero points only, and refuses any other path or a bad value", async () => {
  const w = world();
  const actor = w.makeActor({ type: "character", name: "A", flags: {}, system: { resources: { heroPoints: { value: 3 } } } });
  const ok = await w.applier.apply(frame("set_play", { document_id: actor.id, values: [{ path: "system.resources.heroPoints.value", value: 1 }] }));
  assert.equal(ok.ok, true, ok.error);
  assert.equal(actor.system.resources.heroPoints.value, 1);
  const hp = await w.applier.apply(frame("set_play", { document_id: actor.id, values: [{ path: "system.attributes.hp.value", value: 0 }] }, "c2"));
  assert.equal(hp.frame.error_code, "not_allowed");
  const big = await w.applier.apply(frame("set_play", { document_id: actor.id, values: [{ path: "system.resources.heroPoints.value", value: 99 }] }, "c3"));
  assert.equal(big.frame.error_code, "invalid");
  const npc = w.makeActor({ type: "npc", name: "N", flags: {}, system: {} });
  const refused = await w.applier.apply(frame("set_play", { document_id: npc.id, values: [{ path: "system.resources.heroPoints.value", value: 1 }] }, "c4"));
  assert.equal(refused.frame.error_code, "not_allowed");
});

test("set_play sets a linked character's portrait and token, and nothing else (#1464)", async () => {
  const w = world();
  const actor = w.makeActor({ type: "character", name: "A", flags: { "quest-board": { link: "L1" } }, system: {} });
  const img = "https://qb.example/api/foundry/img/abc123.webp";
  const ok = await w.applier.apply(frame("set_play", { document_id: actor.id, values: [], picture: { img } }));
  assert.equal(ok.ok, true, ok.error);
  assert.equal(actor.img, img);
  assert.equal(actor.prototypeToken.texture.src, img);
  const bad = await w.applier.apply(frame("set_play", { document_id: actor.id, values: [], picture: { img: "javascript:alert(1)" } }, "c2"));
  assert.equal(bad.frame.error_code, "invalid");
  const extra = await w.applier.apply(frame("set_play", { document_id: actor.id, values: [], picture: { img, name: "x" } }, "c3"));
  assert.equal(extra.frame.error_code, "invalid");
  const empty = await w.applier.apply(frame("set_play", { document_id: actor.id, values: [] }, "c4"));
  assert.equal(empty.frame.error_code, "invalid");
  const theirs = w.makeActor({ type: "character", name: "B", flags: {}, system: {} });
  const refused = await w.applier.apply(frame("set_play", { document_id: theirs.id, values: [], picture: { img } }, "c5"));
  assert.equal(refused.frame.error_code, "not_allowed");
  assert.equal(theirs.img, undefined);
  // An actor the GM linked by hand, sent with adopt: taken on, once (#1765).
  const adopted = await w.applier.apply(frame("set_play", { document_id: theirs.id, values: [], picture: { img }, adopt: true, link: "L2" }, "c6"));
  assert.equal(adopted.ok, true, adopted.error);
  assert.equal(theirs.img, img);
  assert.equal(theirs.flags["quest-board"].link, "L2");
  const other = w.makeActor({ type: "character", name: "C", flags: {}, system: {} });
  const unnamed = await w.applier.apply(frame("set_play", { document_id: other.id, values: [], picture: { img }, adopt: true }, "c7"));
  assert.equal(unnamed.frame.error_code, "not_allowed");
});

test("the character kinds are refused when the module cannot apply them", async () => {
  const applier = createApplier({ actors: () => [], getActor: () => null, createActor: async () => ({}), updateActor: async () => ({}), fromCompendium: async () => null, log: { debug() {} } });
  const out = await applier.apply(frame("create_character", { document: doc() }));
  assert.equal(out.frame.error_code, "not_allowed");
});

test("system paths: ownership, flags of others, hp and unknown skills are refused", () => {
  assert.throws(() => checkSystem({ attributes: { hp: { value: 1 } } }, true), /Wayside Table can't write/);
  assert.throws(() => checkSystem({ skills: { madeup: { rank: 1 } } }, true), /Wayside Table can't write/);
  assert.throws(() => checkSystem({ details: { level: { value: 99 } } }, true), /level/);
  assert.throws(() => checkSystem({ skills: { athletics: { rank: 9 } } }, true), /rank/);
  assert.deepEqual(checkSystem({ skills: { athletics: { rank: 2 } } }, false), { "system.skills.athletics.rank": 2 });
});

test("items: overlay keys are an allow-list, references are shaped", () => {
  assert.throws(() => checkItem({ ...feat, system: { description: "x" } }), /Wayside Table can't write/);
  assert.throws(() => checkItem({ ...feat, compendium: { pack: "../x", id: "A" } }), /malformed/);
  assert.throws(() => checkItem({ ...feat, type: "action" }), /allowed/);
  assert.throws(() => checkItem({ row: "r", type: "feat", name: "x", compendium: null }), /compendium/);
  assert.equal(checkItem({ row: "r", type: "lore", name: "Witch Lore", compendium: null, system: { proficient: { value: 2 } } }).overlay.proficient.value, 2);
});

test("the character watcher and the applier never log a payload", async () => {
  const logged = [];
  const w = world();
  const applier = createApplier({ characters: createCharacterApplier({ actors: () => w.actors, getActor: () => null, createActor: async () => { throw new Error("boom Secret"); }, updateActor: async () => {}, fromCompendium: async () => null, actorItems: () => [], createItems: async () => [], updateItem: async () => {}, deleteItems: async () => {}, readBuild: () => null, getProperty }), actors: () => [], getActor: () => null, createActor: async () => ({}), updateActor: async () => ({}), fromCompendium: async () => null, log: { debug: (m) => logged.push(m) } });
  await applier.apply(frame("create_character", { document: doc({ name: "Secret Name" }), items: [] }));
  assert.ok(logged.every((m) => !m.includes("Secret")));
  assert.ok(createCharacters);
});

test("set_play marked stale is ignored and changes nothing", async () => {
  const w = world();
  const actor = w.makeActor({ type: "character", name: "A", flags: {}, system: { resources: { heroPoints: { value: 3 } } } });
  const out = await w.applier.apply(frame("set_play", { document_id: actor.id, stale: true, values: [{ path: "system.resources.heroPoints.value", value: 1 }] }));
  assert.equal(out.ok, false);
  assert.equal(actor.system.resources.heroPoints.value, 3);
});

const LONGSWORD = { _id: "y", name: "Longsword", type: "weapon", system: { slug: "longsword" }, _stats: {} };
const HUMAN = { _id: "z", name: "Human", type: "ancestry", system: { slug: "human" }, _stats: {} };

test("a row with no compendium reference is looked up by name in the system's pack", async () => {
  const w = world({
    compendium: { "pf2e.equipment-srd.LS1": LONGSWORD, "pf2e.ancestries.HU1": HUMAN, ...COMP },
    packs: { "pf2e.equipment-srd": { longsword: "LS1" }, "pf2e.ancestries": { human: "HU1" }, "pf2e.feats-srd": { toughness: "AmP0qu7c5dlBSath" } },
  });
  const items = [
    { row: "single:ancestry", type: "ancestry", name: "Human", compendium: null, lookup: true },
    { row: "r2", type: "equipment", name: "Longsword", compendium: null, lookup: true, system: { quantity: 1 } },
    { row: "r3", type: "feat", name: "Toughness", compendium: null, lookup: true },
    { row: "r4", type: "feat", name: "Homebrew Feat", compendium: null, lookup: true },
    { row: "r5", type: "equipment", name: "Lucky Pebble", compendium: null, lookup: true, system: { quantity: 1 } },
  ];
  const out = await w.applier.apply(frame("create_character", { document: doc(), items, keep: items.map((i) => i.row) }));
  assert.equal(out.ok, true, out.error);
  const made = w.actors[0].items;
  assert.deepEqual(made.map((i) => [i.name, i.type]).sort(), [["Human", "ancestry"], ["Longsword", "weapon"], ["Lucky Pebble", "equipment"], ["Toughness", "feat"]]);
  // Not in the pack: reported by name, never made.
  assert.deepEqual(out.result.missing, ["Homebrew Feat"]);
  assert.equal(out.result.items.skipped, 1);
});

test("a looked-up row already on the actor from the same compendium entry is not made twice", async () => {
  const w = world({ compendium: { "pf2e.equipment-srd.LS1": LONGSWORD }, packs: { "pf2e.equipment-srd": { longsword: "LS1" } } });
  const actor = w.makeActor({ type: "character", name: "Seelah", flags: { "quest-board": { link: "L1" } } });
  actor.items.push({ id: "I0", name: "Longsword", type: "weapon", system: {}, _stats: { compendiumSource: "Compendium.pf2e.equipment-srd.Item.LS1" } });
  const items = [{ row: "r2", type: "equipment", name: "Longsword", compendium: null, lookup: true, system: { quantity: 2 } }];
  const out = await w.applier.apply(frame("update_character", { document_id: actor.id, document: doc(), items, keep: ["r2"] }));
  assert.equal(out.ok, true, out.error);
  assert.equal(actor.items.length, 1);
  assert.equal(actor.items[0].system.quantity, 2);
});

test("a lookup for a type with no pack, or without the flag, is still refused", async () => {
  const w = world();
  const out = await w.applier.apply(frame("create_character", { document: doc(), items: [{ row: "r9", type: "feat", name: "X", compendium: null }] }));
  assert.equal(out.ok, false);
});

const ROGUE = { _id: "r", name: "Rogue", type: "class", system: { rules: [{ key: "ChoiceSet", flag: "racket", prompt: "Select a racket" }] }, _stats: {} };

test("the class's one choice is answered with the sheet's subclass, so Foundry needn't ask", async () => {
  const w = world({ compendium: { "pf2e.classes.RO1": ROGUE }, packs: { "pf2e.classes": { rogue: "RO1" }, "pf2e.classfeatures": { "thief racket": "TH1" } } });
  const items = [{ row: "single:class", type: "class", name: "Rogue", compendium: null, lookup: true, subclass: "Thief" }];
  const out = await w.applier.apply(frame("create_character", { document: doc(), items, keep: ["single:class"] }));
  assert.equal(out.ok, true, out.error);
  const cls = w.actors[0].items[0];
  assert.deepEqual(cls.flags.pf2e.rulesSelections, { racket: "Compendium.pf2e.classfeatures.Item.TH1" });
});

test("a subclass it can't place is left for Foundry to ask", async () => {
  const two = { ...ROGUE, system: { rules: [{ key: "ChoiceSet", flag: "a" }, { key: "ChoiceSet", flag: "b" }] } };
  const w = world({ compendium: { "pf2e.classes.RO1": two }, packs: { "pf2e.classes": { rogue: "RO1" }, "pf2e.classfeatures": { thief: "TH1" } } });
  const items = [{ row: "single:class", type: "class", name: "Rogue", compendium: null, lookup: true, subclass: "Thief" }];
  await w.applier.apply(frame("create_character", { document: doc(), items, keep: ["single:class"] }));
  assert.equal(w.actors[0].items[0].flags.pf2e, undefined);
});

test("a heritage is also tried with its ancestry's name", async () => {
  const VH = { _id: "v", name: "Versatile Human", type: "heritage", system: {}, _stats: {} };
  const w = world({ compendium: { "pf2e.heritages.VH1": VH }, packs: { "pf2e.heritages": { "versatile human": "VH1" } } });
  const items = [{ row: "single:heritage", type: "heritage", name: "Versatile", compendium: null, lookup: true, also: ["Versatile Human"] }];
  const out = await w.applier.apply(frame("create_character", { document: doc(), items, keep: ["single:heritage"] }));
  assert.equal(out.ok, true, out.error);
  assert.equal(w.actors[0].items[0].name, "Versatile Human");
  assert.deepEqual(out.result.missing, []);
});

test("a rune or a bracketed detail is left out of a name for a second try", () => {
  assert.equal(baseName("+1 striking rapier"), "rapier");
  assert.equal(baseName("+2 greater striking Longsword"), "Longsword");
  assert.equal(baseName("Rope (50 feet)"), "Rope");
  assert.equal(baseName("Healing Potion (Minor)"), "Healing Potion");
  assert.equal(baseName("Dagger"), "Dagger");
});

test("feats and gear are made in one call after the class and ancestry, one by one", async () => {
  const w = world({
    compendium: { "pf2e.equipment-srd.LS1": LONGSWORD, "pf2e.ancestries.HU1": HUMAN, "pf2e.classes.RO1": ROGUE, ...COMP },
    packs: { "pf2e.equipment-srd": { longsword: "LS1" }, "pf2e.ancestries": { human: "HU1" }, "pf2e.classes": { rogue: "RO1" }, "pf2e.feats-srd": { toughness: "AmP0qu7c5dlBSath" } },
  });
  const items = [
    { row: "r2", type: "equipment", name: "Longsword", compendium: null, lookup: true, system: { quantity: 1 } },
    { row: "single:class", type: "class", name: "Rogue", compendium: null, lookup: true },
    { row: "r3", type: "feat", name: "Toughness", compendium: null, lookup: true },
    { row: "single:ancestry", type: "ancestry", name: "Human", compendium: null, lookup: true },
  ];
  const out = await w.applier.apply(frame("create_character", { document: doc(), items, keep: items.map((i) => i.row) }));
  assert.equal(out.ok, true, out.error);
  const calls = w.log.filter(([k]) => k === "createCall").map(([, n]) => n);
  assert.deepEqual(calls, [1, 1, 2]);
  assert.equal(out.result.items.created, 4);
});

test("a feat a single already granted is updated, not made twice", async () => {
  const SAILOR = { _id: "s", name: "Sailor", type: "background", system: {}, _stats: {} };
  const w = world({ compendium: { "pf2e.backgrounds.SA1": SAILOR, ...COMP }, packs: { "pf2e.backgrounds": { sailor: "SA1" }, "pf2e.feats-srd": { toughness: "AmP0qu7c5dlBSath" } } });
  const actor = w.makeActor({ type: "character", name: "Seelah", flags: { "quest-board": { link: "L1" } } });
  // As if the background had granted the feat already.
  actor.items.push({ id: "G1", name: "Toughness", type: "feat", system: {}, _stats: { compendiumSource: "Compendium.pf2e.feats-srd.Item.AmP0qu7c5dlBSath" } });
  const items = [{ row: "r3", type: "feat", name: "Toughness", compendium: null, lookup: true, system: { location: "general-3" } }];
  await w.applier.apply(frame("update_character", { document_id: actor.id, document: doc(), items, keep: ["r3"] }));
  assert.equal(actor.items.filter((i) => i.name === "Toughness").length, 1);
});

test("a weapon's runes go on the item, made or already there", async () => {
  const w = world({ compendium: { "pf2e.equipment-srd.LS1": LONGSWORD }, packs: { "pf2e.equipment-srd": { longsword: "LS1" } } });
  const items = [{ row: "r2", type: "equipment", name: "Longsword", compendium: null, lookup: true, system: { quantity: 1, runes: { potency: 1, striking: 1 } } }];
  const out = await w.applier.apply(frame("create_character", { document: doc(), items, keep: ["r2"] }));
  assert.equal(out.ok, true, out.error);
  const sword = w.actors[0].items[0];
  assert.deepEqual(sword.system.runes, { potency: 1, striking: 1 });
  const again = await w.applier.apply(frame("update_character", { document_id: w.actors[0].id, document: doc(), items: [{ ...items[0], system: { quantity: 1, runes: { potency: 2, striking: 1 } } }], keep: ["r2"] }, "c2"));
  assert.equal(again.ok, true, again.error);
  assert.equal(sword.system.runes.potency, 2);
  const bad = await w.applier.apply(frame("create_character", { document: doc({ flags: { "quest-board": { link: "L9" } } }), items: [{ ...items[0], system: { runes: { property: "flaming" } } }] }, "c3"));
  assert.equal(bad.ok, false);
});

test("the GM is told only when items are about to be made", async () => {
  const w = world({ compendium: COMP, packs: { "pf2e.feats-srd": { toughness: "AmP0qu7c5dlBSath" } } });
  const items = [{ row: "r3", type: "feat", name: "Toughness", compendium: null, lookup: true }];
  await w.applier.apply(frame("create_character", { document: doc(), items, keep: ["r3"] }));
  assert.deepEqual(w.log.filter(([k]) => k === "building"), [["building", "Seelah"]]);
  // The same again: nothing to make, nothing said.
  await w.applier.apply(frame("update_character", { document_id: w.actors[0].id, document: doc(), items, keep: ["r3"] }, "c2"));
  assert.equal(w.log.filter(([k]) => k === "building").length, 1);
});

test("pf2e's questions are answered from the sheet's names only while the payload is applied", async () => {
  const w = world({ compendium: COMP, packs: { "pf2e.feats-srd": { toughness: "AmP0qu7c5dlBSath" } } });
  const items = [{ row: "r3", type: "feat", name: "Toughness", compendium: null, lookup: true }];
  await w.applier.apply(frame("create_character", { document: doc(), items, keep: ["r3"], answers: ["Thief", "Nimble Dodge", 7, ""] }));
  const kinds = w.log.map(([k]) => k);
  assert.deepEqual(w.log.find(([k]) => k === "answering"), ["answering", ["Thief", "Nimble Dodge"]]);
  // Started before the first item is made, stopped after the last.
  assert.ok(kinds.indexOf("answering") < kinds.indexOf("createItem"));
  assert.ok(kinds.lastIndexOf("createItem") < kinds.indexOf("stopped"));
});

test("answering stops even when the apply fails", async () => {
  const w = world({ compendium: COMP });
  const out = await w.applier.apply(frame("create_character", { document: doc(), items: [{ row: "r9", type: "feat", name: "X", compendium: null }], answers: ["Thief"] }));
  assert.equal(out.ok, false);
  const kinds = w.log.map(([k]) => k);
  if (kinds.includes("answering")) assert.ok(kinds.includes("stopped"));
});

test("a record of coins and loot alone doesn't make an actor Wayside Table's (#1769)", async () => {
  const w = world();
  const img = "https://qb.example/media/p.png";
  const theirs = w.makeActor({ type: "character", name: "Theirs", flags: { "quest-board": { ledger: ["x"] } }, system: {} });
  const sent = await w.applier.apply(frame("update_character", { document_id: theirs.id, document: doc(), items: [] }));
  assert.equal(sent.frame.error_code, "not_allowed");
  const shown = await w.applier.apply(frame("set_play", { document_id: theirs.id, values: [], picture: { img } }, "c2"));
  assert.equal(shown.frame.error_code, "not_allowed");
  assert.equal(theirs.img, undefined);
  const adopted = await w.applier.apply(frame("update_character", { document_id: theirs.id, adopt: true, document: doc(), items: [] }, "c3"));
  assert.equal(adopted.ok, true, adopted.error);
  assert.equal(theirs.flags["quest-board"].link, "L1");
  assert.deepEqual(theirs.flags["quest-board"].ledger, ["x"]);
});
