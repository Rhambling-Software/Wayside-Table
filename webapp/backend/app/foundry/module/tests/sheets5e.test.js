import { test } from "node:test";
import assert from "node:assert/strict";
import { createCharacterApplier } from "../scripts/sheets.js";
import { checkSystem5e, checkItem5e, grantsOf, advancementsOf } from "../scripts/sheets5e.js";

// Invented content in the shape of dnd5e 6.x compendium entries (names only,
// no rules text): enough to drive every path of the applier with fakes.
const getProperty = (doc, path) => path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), doc);
const setDeep = (o, path, v) => { const k = path.split("."); let n = o; k.slice(0, -1).forEach((x) => { n = n[x] ??= {}; }); n[k.at(-1)] = v; };
let seq = 0;

const grantAdv = (level, ...uuids) => ({ type: "ItemGrant", level, configuration: { items: uuids.map((uuid) => ({ uuid, optional: false })) }, value: {} });

function packs() {
  const doc = (pack, _id, name, type, system = {}) => [`${pack}.${_id}`, { _id, name, type, system, flags: {} }];
  return Object.fromEntries([
    doc("dnd5e.classes24", "rgr", "Ranger", "class", {
      identifier: "ranger",
      levels: 1,
      advancement: {
        hpAdv: { type: "HitPoints", value: {} },
        g1: grantAdv(1, "Compendium.dnd5e.classes24.Item.fe1"),
        g2: grantAdv(2, "Compendium.dnd5e.classes24.Item.fe2"),
        g5: grantAdv(5, "Compendium.dnd5e.classes24.Item.fe5"),
        sub: { type: "Subclass", level: 3, value: {} },
      },
    }),
    doc("dnd5e.classes24", "fe1", "Favored Enemy", "feat", { type: { value: "class" } }),
    doc("dnd5e.classes24", "fe2", "Deft Explorer", "feat", { type: { value: "class" } }),
    doc("dnd5e.classes24", "fe5", "Extra Attack", "feat", { type: { value: "class" } }),
    doc("dnd5e.classes24", "hun", "Hunter", "subclass", { classIdentifier: "ranger", advancement: { s3: grantAdv(3, "Compendium.dnd5e.classes24.Item.hp3"), s7: grantAdv(7, "Compendium.dnd5e.classes24.Item.hp7") } }),
    doc("dnd5e.classes24", "hp3", "Hunter's Prey", "feat", { type: { value: "class" } }),
    doc("dnd5e.classes24", "hp7", "Defensive Tactics", "feat", { type: { value: "class" } }),
    doc("dnd5e.origins24", "hum", "Human", "race", { advancement: { r0: grantAdv(0, "Compendium.dnd5e.origins24.Item.skl") } }),
    doc("dnd5e.origins24", "skl", "Skillful", "feat", { type: { value: "race" } }),
    doc("dnd5e.origins24", "sol", "Soldier", "background", { advancement: { b0: grantAdv(0, "Compendium.dnd5e.feats24.Item.sav") } }),
    doc("dnd5e.feats24", "sav", "Savage Attacker", "feat", { type: { value: "feat" } }),
    doc("dnd5e.items", "lbw", "Longbow", "weapon", { quantity: 1, equipped: false }),
    doc("dnd5e.spells24", "cur", "Cure Wounds", "spell", { level: 1 }),
    doc("dnd5e.spells24", "hmk", "Hunter's Mark", "spell", { level: 1 }),
  ]);
}

function world({ compendium = packs() } = {}) {
  const actors = [];
  const log = [];
  const finds = [];
  const makeActor = (data) => {
    const a = { id: `A${++seq}`, type: data.type, name: data.name, flags: data.flags ?? {}, system: data.system ?? {}, items: [] };
    a.system.attributes = { ...(a.system.attributes ?? {}), hp: { max: 28, value: 0 } };
    // What dnd5e derives from the class: a level-3 ranger's three 1st-level slots.
    a.system.spells = { spell1: { max: 3, value: 0 }, spell2: { max: 0, value: 0 }, pact: { max: 0, value: 0 } };
    actors.push(a);
    a.update = async (patch) => { log.push(["update", patch]); for (const [k, v] of Object.entries(patch)) setDeep(a, k, v); };
    return a;
  };
  const index = Object.values(Object.entries(compendium).reduce((acc, [key, d]) => {
    const pack = key.slice(0, key.lastIndexOf("."));
    (acc[pack] ??= []).push({ pack, _id: d._id, name: d.name, type: d.type });
    return acc;
  }, {})).flat();
  const characters = createCharacterApplier({
    actors: () => actors,
    getActor: (id) => actors.find((a) => a.id === id) ?? null,
    createActor: async (data) => { log.push(["createActor", data]); return makeActor(data); },
    updateActor: (a, patch) => a.update(patch),
    fromCompendium: async (pack, id) => structuredClone(compendium[`${pack}.${id}`] ?? null),
    fromCompendiumMany: async (pack, ids) => ids.map((id) => compendium[`${pack}.${id}`]).filter(Boolean).map((d) => structuredClone(d)),
    actorItems: (a) => a.items,
    createItems: async (a, list) => { log.push(["createCall", list.map((d) => d.name)]); return list.map((d) => { const it = { id: `I${++seq}`, ...structuredClone(d), parent: a }; a.items.push(it); return it; }); },
    updateItem: async (it, patch) => { log.push(["updateItem", it.name, patch]); for (const [k, v] of Object.entries(patch)) setDeep(it, k, v); },
    deleteItems: async (a, ids) => { log.push(["deleteItems", ids]); a.items = a.items.filter((i) => !ids.includes(i.id)); },
    readBuild: (a) => ({ actor: { name: a.name } }),
    getProperty,
    findInPack: async (pack, name, opts = {}) => {
      finds.push([pack, name]);
      const types = opts.type ? [].concat(opts.type) : null;
      const hit = index.find((e) => e.pack === pack && e.name.toLowerCase() === name.toLowerCase() && (!types || types.includes(e.type)));
      return hit?._id ?? null;
    },
    onBuilding: (n) => log.push(["building", n]),
  });
  return { actors, log, characters, finds };
}

const payload = (over = {}) => ({
  system: "dnd5e",
  rules: "2024",
  document: { name: "Wren Ashby", type: "character", system: { abilities: { dex: { value: 16, proficient: 1 } }, skills: { ste: { value: 1 } }, traits: { size: "med", weaponProf: { value: ["sim", "mar"] } } }, flags: { "quest-board": { link: "L1" } } },
  class: { row: "c1", name: "Ranger", compendium: null, lookup: true, levels: 3, hp: { 1: "max", 2: 6, 3: "avg" }, subclass: "Hunter" },
  items: [
    { row: "s1", type: "race", name: "Human", compendium: null, lookup: true },
    { row: "b1", type: "background", name: "Soldier", compendium: null, lookup: true },
    { row: "f1", type: "feat", name: "Savage Attacker", compendium: null, lookup: true },
    { row: "f2", type: "feat", name: "Invented Feat", compendium: null, lookup: true },
    { row: "i1", type: "item", name: "Longbow", compendium: null, lookup: true, system: { quantity: 1, equipped: true, attuned: false } },
    { row: "i2", type: "item", name: "Lucky Pebble", compendium: null, lookup: true, system: { quantity: 2, equipped: false, attuned: false } },
    { row: "p1", type: "spell", name: "Cure Wounds", compendium: null, lookup: true, spell: { method: "spell", prepared: 1 } },
  ],
  keep: ["b1", "c1", "f1", "f2", "i1", "i2", "p1", "s1"],
  play_init: { full_hp: true, inspiration: true },
  ...over,
});

test("a dnd5e send makes the class with its level, hit points and features, by hand", async () => {
  const { actors, log, characters } = world();
  const out = await characters.run("cmd1", "create_character", payload());
  const a = actors[0];
  assert.equal(out.created, true);
  const cls = a.items.find((i) => i.type === "class");
  assert.equal(cls.system.levels, 3);
  assert.deepEqual(cls.system.advancement.hpAdv.value, { 1: "max", 2: 6, 3: "avg" });
  const names = a.items.map((i) => i.name);
  // Granted up to level 3, never beyond: no Extra Attack (5), no Defensive Tactics (7).
  for (const n of ["Favored Enemy", "Deft Explorer", "Hunter", "Hunter's Prey", "Skillful", "Savage Attacker"]) assert.ok(names.includes(n), n);
  assert.ok(!names.includes("Extra Attack") && !names.includes("Defensive Tactics"));
  // Each granted feature is stamped as dnd5e stamps one.
  const fe = a.items.find((i) => i.name === "Favored Enemy");
  assert.equal(fe.flags.dnd5e.advancementOrigin, `${cls.id}.g1`);
  const prey = a.items.find((i) => i.name === "Hunter's Prey");
  assert.equal(prey.flags.dnd5e.advancementOrigin, `${a.items.find((i) => i.type === "subclass").id}.s3`);
  // The background's feat and the sheet's feat of the same name are one item.
  assert.equal(names.filter((n) => n === "Savage Attacker").length, 1);
  // Gear found only in the 2014 rules is used, and said; gear Foundry lacks is loot.
  assert.deepEqual(out.other_edition, ["Longbow"]);
  const bow = a.items.find((i) => i.name === "Longbow");
  assert.equal(bow.system.equipped, true);
  assert.equal(a.items.find((i) => i.name === "Lucky Pebble").type, "loot");
  assert.deepEqual(out.missing, ["Invented Feat"]);
  const spell = a.items.find((i) => i.name === "Cure Wounds");
  assert.equal(spell.system.method, "spell");
  assert.equal(spell.system.prepared, 1);
  assert.equal(spell.system.sourceClass, "ranger");
  // Full HP and inspiration on the first send; build values on the actor.
  assert.equal(a.system.attributes.hp.value, 28);
  assert.equal(a.system.attributes.inspiration, true);
  assert.equal(a.system.abilities.dex.value, 16);
  assert.equal(a.system.skills.ste.value, 1);
  assert.equal(log.filter((l) => l[0] === "building").length, 1);
});

test("a level-up adds what the new levels grant and changes nothing twice", async () => {
  const { actors, log, characters } = world();
  await characters.run("cmd1", "create_character", payload());
  const a = actors[0];
  const before = a.items.length;
  log.length = 0;
  const up = payload({ class: { ...payload().class, levels: 7, hp: { 1: "max", 2: 6, 3: "avg", 4: "avg", 5: 9, 6: "avg", 7: "avg" } }, document_id: a.id });
  await characters.run("cmd2", "update_character", up);
  const cls = a.items.find((i) => i.type === "class");
  assert.equal(cls.system.levels, 7);
  assert.equal(cls.system.advancement.hpAdv.value[5], 9);
  const names = a.items.map((i) => i.name);
  assert.ok(names.includes("Extra Attack") && names.includes("Defensive Tactics"));
  assert.equal(a.items.length, before + 2);
  assert.equal(names.filter((n) => n === "Favored Enemy").length, 1);
});

test("a row that left the sheet goes; an item Wayside Table did not make stays", async () => {
  const { actors, characters } = world();
  await characters.run("cmd1", "create_character", payload());
  const a = actors[0];
  a.items.push({ id: "mine", name: "Family Heirloom", type: "loot", system: {}, flags: {} });
  const p = payload({ document_id: a.id });
  p.items = p.items.filter((i) => i.row !== "i2");
  p.keep = p.keep.filter((k) => k !== "i2");
  await characters.run("cmd2", "update_character", p);
  const names = a.items.map((i) => i.name);
  assert.ok(!names.includes("Lucky Pebble"));
  assert.ok(names.includes("Family Heirloom"));
});

test("the 2014 rules look in the 2014 packs first", async () => {
  const c = packs();
  c["dnd5e.spells.old"] = { _id: "old", name: "Cure Wounds", type: "spell", system: { level: 1 }, flags: {} };
  const { actors, characters } = world({ compendium: c });
  const out = await characters.run("cmd1", "create_character", payload({ rules: "2014" }));
  const spell = actors[0].items.find((i) => i.name === "Cure Wounds");
  assert.equal(spell._stats.compendiumSource, "Compendium.dnd5e.spells.Item.old");
  // The class, species and background exist only as 2024 entries here.
  assert.ok(out.other_edition.includes("Ranger") && !out.other_edition.includes("Longbow"));
});

test("a different class already on an adopted actor is kept, never stacked", async () => {
  const { actors, characters } = world();
  const a = { id: "X1", type: "character", name: "Old", flags: {}, system: {}, items: [{ id: "k", name: "Fighter", type: "class", system: { levels: 3 }, flags: {} }] };
  a.update = async (patch) => { for (const [k, v] of Object.entries(patch)) setDeep(a, k, v); };
  actors.push(a);
  await assert.rejects(characters.run("cmd1", "update_character", payload({ document_id: "X1" })), /Wayside Table didn't make that/);
  const out = await characters.run("cmd2", "update_character", payload({ document_id: "X1", adopt: true }));
  assert.equal(a.items.filter((i) => i.type === "class").length, 1);
  assert.ok(out.items.skipped >= 1);
  assert.equal(a.flags["quest-board"].link, "L1");
});

test("only the allow-listed build paths are written", () => {
  assert.throws(() => checkSystem5e({ attributes: { hp: { value: 5 } } }), /Wayside Table can't write/);
  assert.throws(() => checkSystem5e({ currency: { gp: 5 } }), /Wayside Table can't write/);
  assert.throws(() => checkSystem5e({ abilities: { str: { value: 31 } } }), /malformed/);
  assert.throws(() => checkSystem5e({ skills: { ste: { value: 3 } } }), /malformed/);
  assert.throws(() => checkSystem5e({ traits: { weaponProf: { value: ["exotic"] } } }), /malformed/);
  assert.deepEqual(checkSystem5e({ skills: { ste: { value: 0.5 } }, traits: { size: "sm" } }), { "system.skills.ste.value": 0.5, "system.traits.size": "sm" });
  assert.throws(() => checkItem5e({ row: "r", type: "weapon", name: "x", lookup: true }), /isn't allowed/);
  assert.throws(() => checkItem5e({ row: "r", type: "item", name: "x", lookup: true, system: { price: 5 } }), /Wayside Table can't write/);
  assert.throws(() => checkItem5e({ row: "r", type: "feat", name: "x" }), /compendium reference/);
});

test("grants: by level, optional ones left out, either advancement shape", () => {
  const data = { system: { advancement: { a: grantAdv(1, "Compendium.dnd5e.x.Item.one"), b: { type: "ItemGrant", level: 2, configuration: { items: [{ uuid: "Compendium.dnd5e.x.Item.two", optional: true }] } }, c: grantAdv(4, "Compendium.dnd5e.x.Item.four") } } };
  assert.deepEqual(grantsOf(data, 3).map((g) => g.id), ["one"]);
  assert.deepEqual(grantsOf(data, 4).map((g) => g.id), ["one", "four"]);
  assert.deepEqual(advancementsOf({ system: { advancement: [{ _id: "z", type: "HitPoints" }] } }).map(([id]) => id), ["z"]);
});

test("a Set (dnd5e's statuses, its languages) is read as a list", async () => {
  const { cleanDeep, readActor } = await import("../scripts/character.js");
  assert.deepEqual(cleanDeep(new Set(["prone", "poisoned"])).value, ["prone", "poisoned"]);
  const actor = { statuses: new Set(["prone"]), items: [] };
  const spec = { paths: [{ path: "statuses", deep: true }], item_paths: [], item_types: [] };
  assert.deepEqual(readActor(actor, spec, getProperty).statuses, ["prone"]);
});

test("a payload of another system is refused", async () => {
  const { characters } = world();
  await assert.rejects(characters.run("c", "create_character", { ...payload(), system: "swade" }), /doesn't support/);
});

// ── The rc1 live check ───────────────────────────────────────────────────────

test("a new actor starts with its spell slots full; a later send never touches them", async () => {
  const { actors, characters } = world();
  await characters.run("cmd1", "create_character", { ...payload(), play_init: { full_hp: true, full_slots: true } });
  const a = actors[0];
  assert.equal(a.system.spells.spell1.value, 3);
  assert.equal(a.system.spells.spell2.value, 0); // no slots of that level: left alone
  a.system.spells.spell1.value = 1; // two used in play
  await characters.run("cmd2", "update_character", payload({ document_id: a.id, play_init: undefined }));
  assert.equal(a.system.spells.spell1.value, 1);
});

test("a character left half-made is finished by the next send, and only then starts play (#1766)", async () => {
  const { actors, characters } = world();
  await characters.run("cmd1", "create_character", { ...payload(), play_init: { full_hp: true, full_slots: true } });
  const a = actors[0];
  const made = a.items.length;
  assert.equal(a.flags["quest-board"].building, false);
  // As a tab closed after the class was made would leave it.
  a.items = a.items.filter((i) => i.type === "class");
  a.flags["quest-board"].building = true;
  a.system.attributes.hp.value = 0;
  const out = await characters.run("cmd2", "create_character", { ...payload(), play_init: { full_hp: true, full_slots: true } });
  assert.equal(out.duplicate, true);
  assert.equal(actors.length, 1);
  assert.equal(a.items.length, made);
  assert.equal(a.system.attributes.hp.value, 28);
  assert.equal(a.flags["quest-board"].building, false);
  a.system.attributes.hp.value = 5; // played since
  await characters.run("cmd3", "create_character", { ...payload(), play_init: { full_hp: true } });
  assert.equal(a.items.length, made);
  assert.equal(a.system.attributes.hp.value, 5);
});

test("a spell a feature already cast is matched, never made a second time", async () => {
  const { actors, log, characters } = world();
  await characters.run("cmd1", "create_character", payload());
  const a = actors[0];
  // dnd5e adds Favored Enemy's Hunter's Mark itself, flagged as the feature's.
  a.items.push({ id: "IHM", name: "Hunter's Mark", type: "spell", system: { method: "spell", prepared: 2 }, flags: { dnd5e: { cachedFor: ".Item.fe1.Activity.cast", sourceId: "Compendium.dnd5e.spells24.Item.hmk" } } });
  log.length = 0;
  const items = [...payload().items, { row: "p2", type: "spell", name: "Hunter's Mark", compendium: null, lookup: true, spell: { method: "spell", prepared: 1 } }];
  await characters.run("cmd2", "update_character", payload({ document_id: a.id, items, keep: [...payload().keep, "p2"] }));
  assert.equal(a.items.filter((i) => i.name === "Hunter's Mark").length, 1);
  // The feature's spell is the feature's: not rewritten to the sheet's row.
  assert.ok(!log.some((l) => l[0] === "updateItem" && l[1] === "Hunter's Mark"));
  assert.equal(a.items.find((i) => i.id === "IHM").system.prepared, 2);
});

// ── The rc3 live check ───────────────────────────────────────────────────────

test("a name no pack has is searched for in the lookup packs only, once each", async () => {
  const { characters, finds } = world();
  const items = [{ row: "i9", type: "item", name: "Mystery Widget", compendium: null, lookup: true, system: { quantity: 1 } }];
  await characters.run("cmd1", "create_character", payload({ items, keep: ["c1", "i9"] }));
  const widget = finds.filter(([, n]) => n === "Mystery Widget").map(([p]) => p);
  assert.deepEqual(widget, ["dnd5e.equipment24", "dnd5e.items"]);
});

test("an item the actor already holds by name needs no lookup and is never made twice", async () => {
  const { actors, characters, finds } = world();
  await characters.run("cmd1", "create_character", payload());
  const a = actors[0];
  // Picked up in Foundry (no Wayside Table flag), then brought onto the sheet.
  a.items.push({ id: "IROPE", name: "[test] Rope", type: "loot", system: { quantity: 1 }, flags: {} });
  finds.length = 0;
  const items = [...payload().items, { row: "i9", type: "item", name: "[test] Rope", compendium: null, lookup: true, system: { quantity: 1 } }];
  await characters.run("cmd2", "update_character", payload({ document_id: a.id, items, keep: [...payload().keep, "i9"] }));
  assert.ok(!finds.some(([, n]) => n === "[test] Rope"));
  assert.equal(a.items.filter((i) => i.name === "[test] Rope").length, 1);
});

test("a name not found is remembered: the next send does not search for it again", async () => {
  const { actors, characters, finds } = world();
  await characters.run("cmd1", "create_character", payload());
  const a = actors[0];
  assert.ok(finds.some(([, n]) => n === "Invented Feat"));
  finds.length = 0;
  await characters.run("cmd2", "update_character", payload({ document_id: a.id }));
  assert.ok(!finds.some(([, n]) => n === "Invented Feat"));
});

test("a record of coins and loot alone doesn't make an actor Wayside Table's (#1769)", async () => {
  const { actors, characters } = world();
  const a = { id: "X1", type: "character", name: "Old", flags: { "quest-board": { ledger: ["x"] } }, system: {}, items: [] };
  a.update = async (patch) => { for (const [k, v] of Object.entries(patch)) setDeep(a, k, v); };
  actors.push(a);
  await assert.rejects(characters.run("cmd1", "update_character", payload({ document_id: "X1" })), /Wayside Table didn't make that/);
  await characters.run("cmd2", "update_character", payload({ document_id: "X1", adopt: true }));
  assert.equal(a.flags["quest-board"].link, "L1");
  assert.deepEqual(a.flags["quest-board"].ledger, ["x"]);
});

// ── What an update leaves as Foundry has it (#1770) ───────────────────────────

const levelled = (levels, hp, over = {}) => ({ ...payload().class, levels, hp, ...over });

test("a level the sheet has no hit points for keeps the roll made in Foundry, and says so", async () => {
  const { actors, characters } = world();
  await characters.run("cmd1", "create_character", payload());
  const cls = actors[0].items.find((i) => i.type === "class");
  cls.system.levels = 4;
  cls.system.advancement.hpAdv.value = { 1: "max", 2: 6, 3: "avg", 4: 9 };
  const hp = { 1: "max", 2: 7, 3: "avg", 4: "avg", 5: "avg" };
  const out = await characters.run("cmd2", "update_character", payload({ class: levelled(5, hp, { hp_default: [2, 3, 4, 5] }), document_id: actors[0].id }));
  // Level 2 is written on the sheet, so the sheet's wins whatever the list
  // says; level 5 is new.
  assert.deepEqual(cls.system.advancement.hpAdv.value, { 1: "max", 2: 7, 3: "avg", 4: 9, 5: "avg" });
  assert.equal(cls.system.levels, 5);
  assert.deepEqual(out.hp_kept, [4]);
});

test("a subclass waits for the class level that gives it", async () => {
  const { actors, characters } = world();
  await characters.run("cmd1", "create_character", payload({ class: levelled(2, { 1: "max", 2: 6 }) }));
  assert.ok(!actors[0].items.some((i) => i.type === "subclass"));
  await characters.run("cmd2", "update_character", payload({ document_id: actors[0].id }));
  assert.ok(actors[0].items.some((i) => i.type === "subclass"));
});

test("a payload from before hp_default still sends every level", async () => {
  const { actors, characters } = world();
  await characters.run("cmd1", "create_character", payload());
  const cls = actors[0].items.find((i) => i.type === "class");
  cls.system.advancement.hpAdv.value = { 1: "max", 2: 6, 3: 9 };
  const out = await characters.run("cmd2", "update_character", payload({ document_id: actors[0].id }));
  assert.equal(cls.system.advancement.hpAdv.value[3], "avg");
  assert.equal("hp_kept" in out, false);
});

test("an actor with two classes keeps its class levels, and gains no features for a level it hasn't got", async () => {
  const { actors, characters } = world();
  await characters.run("cmd1", "create_character", payload());
  const a = actors[0];
  a.items.push({ id: "K2", name: "Rogue", type: "class", system: { identifier: "rogue", levels: 2 }, flags: {}, parent: a });
  const cls = a.items.find((i) => i.name === "Ranger");
  const before = structuredClone(cls.system.advancement.hpAdv.value);
  const out = await characters.run("cmd2", "update_character", payload({ class: levelled(5, { 1: "max", 2: 6, 3: "avg", 4: 8, 5: 8 }), document_id: a.id }));
  assert.equal(cls.system.levels, 3);
  assert.deepEqual(cls.system.advancement.hpAdv.value, before);
  assert.equal(a.items.find((i) => i.id === "K2").system.levels, 2);
  assert.ok(!a.items.some((i) => i.name === "Extra Attack"));
  assert.equal(out.multiclass, true);
});

test("an update keeps the single weapons, single armors and half proficiency only Foundry can hold", async () => {
  const { actors, characters } = world();
  await characters.run("cmd1", "create_character", payload());
  const a = actors[0];
  a.system.traits.weaponProf.value = new Set(["sim", "mar", "longsword"]);
  setDeep(a, "system.traits.armorProf.value", ["hvy", "breastplate"]);
  setDeep(a, "system.skills.ath.value", 0.5);
  setDeep(a, "system.skills.arc.value", 1);
  const doc = payload().document;
  const system = { ...doc.system, skills: { ste: { value: 1 }, ath: { value: 0 }, arc: { value: 0 } }, traits: { weaponProf: { value: ["sim"] }, armorProf: { value: ["lgt"] } } };
  await characters.run("cmd2", "update_character", payload({ document: { ...doc, system }, document_id: a.id }));
  assert.deepEqual(a.system.traits.weaponProf.value, ["sim", "longsword"]); // "mar" left the sheet
  assert.deepEqual(a.system.traits.armorProf.value, ["lgt", "breastplate"]);
  assert.equal(a.system.skills.ath.value, 0.5);
  assert.equal(a.system.skills.arc.value, 0);
});

test("a send leaves the number of potions Foundry has left (#1774)", async () => {
  const [key, potion] = ["dnd5e.items.pot", { _id: "pot", name: "Test Potion", type: "consumable", system: { quantity: 1 }, flags: {} }];
  const { actors, characters } = world({ compendium: { ...packs(), [key]: potion } });
  const row = { row: "i9", type: "item", name: "Test Potion", compendium: null, lookup: true, system: { quantity: 3 } };
  const sent = { items: [...payload().items, row], keep: [...payload().keep, "i9"] };
  await characters.run("cmd1", "create_character", payload(sent));
  const a = actors[0];
  const held = () => a.items.filter((i) => i.name === "Test Potion");
  assert.equal(held().length, 1);
  held()[0].system.quantity = 1; // two drunk in Foundry
  await characters.run("cmd2", "update_character", payload({ ...sent, document_id: a.id }));
  assert.equal(held().length, 1);
  assert.equal(held()[0].system.quantity, 1);
});
