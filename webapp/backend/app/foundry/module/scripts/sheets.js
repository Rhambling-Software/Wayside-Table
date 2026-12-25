// Applying `create_character`, `update_character` and `set_play` (#1249).
// Contract: docs/design/foundry-sheets.md, sections 2 and 6. No Foundry
// globals in here: the world is reached through injected functions.
//
// The module trusts nothing in a payload beyond its allow-lists: every path an
// actor document may carry, every key of an item's overlay, every play path is
// named below, and anything else is refused. It never writes ownership,
// folders, macros or another module's flags, never touches an item it did not
// make except to give it the few properties the sheet owns, and never logs a
// payload.

import { Refused, Stopped, FLAG_SCOPE, imgAllowed } from "./apply.js";
import { checkSpec } from "./character.js";
import { createDnd5eApplier } from "./sheets5e.js";
import { createHoneyHeistApplier } from "./sheetsHoneyHeist.js";
import { checkLedger, createLedger } from "./ledger.js";

const ID_RE = /^[A-Za-z0-9]{1,64}$/;
const PACK_RE = /^[a-z0-9_-]+\.[a-z0-9_-]+$/i;
export const ITEMS_MAX = 400;
export const BUILD_RESULT_BYTES = 40 * 1024;
export const PLAY_PATHS = Object.freeze(["system.resources.heroPoints.value"]);
const ABILITIES = ["str", "dex", "con", "int", "wis", "cha"];
const SKILLS = ["acrobatics", "arcana", "athletics", "crafting", "deception", "diplomacy", "intimidation", "medicine", "nature", "occultism", "performance", "religion", "society", "stealth", "survival", "thievery"];
const SINGLES = ["ancestry", "heritage", "background", "class", "deity"];
const ITEM_TYPES = ["feat", "spell", "weapon", "armor", "shield", "equipment", "backpack", "treasure", "consumable", "ammo", "lore", ...SINGLES];
const PLAY_ITEMS = ["consumable", "ammo"];
const CARRY = ["worn", "held", "stowed", "dropped"];
const TRADITIONS = ["arcane", "divine", "occult", "primal"];

/** Where a row Wayside Table has no compendium reference for is looked up by
 *  name (#1440): the system's own packs, by item type. */
export const LOOKUP_PACKS = Object.freeze({
  ancestry: ["pf2e.ancestries"],
  heritage: ["pf2e.heritages"],
  background: ["pf2e.backgrounds"],
  class: ["pf2e.classes"],
  deity: ["pf2e.deities"],
  feat: ["pf2e.feats-srd"],
  spell: ["pf2e.spells-srd"],
  equipment: ["pf2e.equipment-srd"],
  weapon: ["pf2e.equipment-srd"],
  armor: ["pf2e.equipment-srd"],
  shield: ["pf2e.equipment-srd"],
  backpack: ["pf2e.equipment-srd"],
  treasure: ["pf2e.equipment-srd"],
  consumable: ["pf2e.equipment-srd"],
  ammo: ["pf2e.equipment-srd"],
});
export const MISSING_MAX = 50;
/** Another module refused the actor: Foundry answers nothing, not an error. */
export const NOT_MADE = "Foundry didn't create the actor.";
/** Where a class's subclass (a racket, a muse, a doctrine…) is found by name. */
export const SUBCLASS_PACK = "pf2e.classfeatures";

/** A sheet's item name as pf2e's compendium names the base item: runes
 *  ("+1 striking rapier" → "rapier") and a bracketed detail ("Rope (50
 *  feet)" → "Rope") left out (#1443). The full name is always tried first. */
export function baseName(name) {
  return String(name ?? "")
    .replace(/\s*\([^)]*\)\s*$/, "")
    .replace(/^\+\d+\s+/, "")
    .replace(/^(?:(?:greater|major)\s+)?(?:striking|resilient)\s+/i, "")
    .trim();
}

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const isInt = (v) => Number.isInteger(v);
const qb = (doc) => doc?.flags?.[FLAG_SCOPE] ?? null;

/** The build paths an actor document may carry (create and update). */
export function systemPathAllowed(path, manual) {
  if (["details.level.value", "details.keyability.value", "details.languages.value", "traits.size.value"].includes(path)) return true;
  if (path === "build.attributes.manual") return true;
  let m = /^skills\.([a-z]+)\.rank$/.exec(path);
  if (m) return SKILLS.includes(m[1]);
  m = /^abilities\.([a-z]+)\.mod$/.exec(path);
  return Boolean(m) && ABILITIES.includes(m[1]) && manual === true;
}

function leaves(obj, prefix = "", out = []) {
  for (const [k, v] of Object.entries(obj)) {
    const p = prefix ? `${prefix}.${k}` : k;
    if (isObj(v)) leaves(v, p, out);
    else out.push([p, v]);
  }
  return out;
}

/** The system data of a payload, checked leaf by leaf; returns a patch of
 *  dotted paths. Throws Refused for a path off the list. *manual* says
 *  whether the target takes typed ability modifiers (an actor Wayside Table made
 *  in manual mode): for any other, abilities are dropped, not refused. */
export function checkSystem(system, manual) {
  if (system === undefined) return {};
  if (!isObj(system)) throw new Refused("invalid", "The document's system data is malformed.");
  const patch = {};
  const makingManual = system.build?.attributes?.manual === true;
  for (const [path, value] of leaves(system)) {
    if (path.startsWith("abilities.") && !(manual || makingManual)) continue;
    if (!systemPathAllowed(path, manual || makingManual)) throw new Refused("not_allowed", "Wayside Table can't write that part of an actor.");
    if (path.endsWith(".rank") && !(isInt(value) && value >= 0 && value <= 4)) throw new Refused("invalid", "A proficiency rank is malformed.");
    if (path.endsWith(".mod") && !(typeof value === "number" && Number.isFinite(value) && value >= -10 && value <= 20)) throw new Refused("invalid", "An ability modifier is malformed.");
    if (path === "details.level.value" && !(isInt(value) && value >= 1 && value <= 20)) throw new Refused("invalid", "The level is malformed.");
    if (path === "details.keyability.value" && !ABILITIES.includes(value)) throw new Refused("invalid", "The key attribute is malformed.");
    if (path === "traits.size.value" && !["tiny", "sm", "med", "lg", "huge", "grg"].includes(value)) throw new Refused("invalid", "The size is malformed.");
    if (path === "details.languages.value" && !(Array.isArray(value) && value.length <= 50 && value.every((x) => typeof x === "string" && /^[a-z0-9-]{1,40}$/.test(x)))) throw new Refused("invalid", "The languages are malformed.");
    if (path === "build.attributes.manual" && value !== true) throw new Refused("invalid", "Only manual mode can be set.");
    patch[`system.${path}`] = value;
  }
  return patch;
}

/** One item spec of a payload, checked. Throws Refused. */
export function checkItem(it) {
  if (!isObj(it)) throw new Refused("invalid", "An item is malformed.");
  if (typeof it.row !== "string" || it.row.length < 1 || it.row.length > 80) throw new Refused("invalid", "An item has no row.");
  if (!ITEM_TYPES.includes(it.type)) throw new Refused("not_allowed", "That kind of item isn't allowed.");
  if (typeof it.name !== "string" || !it.name.trim() || it.name.length > 200) throw new Refused("invalid", "An item has no name.");
  if (it.compendium !== null && it.compendium !== undefined) {
    if (!isObj(it.compendium) || !PACK_RE.test(String(it.compendium.pack)) || !ID_RE.test(String(it.compendium.id))) {
      throw new Refused("invalid", "A compendium reference is malformed.");
    }
  } else if (!["lore", "equipment"].includes(it.type) && !(it.lookup === true && LOOKUP_PACKS[it.type])) {
    throw new Refused("invalid", "That item needs a compendium reference.");
  }
  const overlay = {};
  const sys = it.system;
  if (sys !== undefined) {
    if (!isObj(sys)) throw new Refused("invalid", "An item's data is malformed.");
    for (const [k, v] of Object.entries(sys)) {
      if (k === "location" && typeof v === "string" && /^(ancestry|class|skill|general|archetype|bonus)-\d{1,2}$/.test(v)) overlay.location = v;
      else if (k === "quantity" && isInt(v) && v >= 0 && v <= 100000) overlay.quantity = v;
      else if (k === "proficient" && isObj(v) && isInt(v.value) && v.value >= 0 && v.value <= 4) overlay.proficient = { value: v.value };
      else if (k === "equipped" && isObj(v) && CARRY.includes(v.carryType)) {
        const e = { carryType: v.carryType };
        if (isInt(v.handsHeld) && v.handsHeld >= 0 && v.handsHeld <= 2) e.handsHeld = v.handsHeld;
        if (typeof v.inSlot === "boolean") e.inSlot = v.inSlot;
        if (typeof v.invested === "boolean") e.invested = v.invested;
        overlay.equipped = e;
      } else if (k === "runes" && isObj(v)) {
        // A weapon's or armour's fundamental runes (#1447), nothing else.
        const r = {};
        for (const [rk, top] of [["potency", 4], ["striking", 3], ["resilient", 3]]) {
          if (v[rk] === undefined) continue;
          if (!(isInt(v[rk]) && v[rk] >= 0 && v[rk] <= top)) throw new Refused("invalid", "A rune is malformed.");
          r[rk] = v[rk];
        }
        if (Object.keys(v).some((rk) => !["potency", "striking", "resilient"].includes(rk))) throw new Refused("not_allowed", "Wayside Table can't write that part of an item.");
        overlay.runes = r;
      } else throw new Refused("not_allowed", "Wayside Table can't write that part of an item.");
    }
  }
  if (it.entry !== undefined && !["main", "focus"].includes(it.entry)) throw new Refused("invalid", "A spell's entry is malformed.");
  return { ...it, overlay };
}

function checkSpellcasting(sc) {
  if (sc === undefined || sc === null) return null;
  if (!isObj(sc) || !TRADITIONS.includes(sc.tradition) || !["prepared", "spontaneous"].includes(sc.prepared) || !ABILITIES.includes(sc.ability)) {
    throw new Refused("invalid", "The spellcasting block is malformed.");
  }
  const slots = {};
  for (const [k, v] of Object.entries(isObj(sc.slots) ? sc.slots : {})) {
    if (!/^slot(10|[1-9])$/.test(k) || !isObj(v) || !isInt(v.max) || v.max < 0 || v.max > 20) throw new Refused("invalid", "A slot is malformed.");
    slots[k] = { max: v.max };
  }
  return { tradition: sc.tradition, prepared: sc.prepared, ability: sc.ability, proficiency: isInt(sc.proficiency) ? Math.max(0, Math.min(4, sc.proficiency)) : 1, name: String(sc.name ?? "Spells").slice(0, 100), slots };
}

/**
 * deps (all of apply.js's, plus):
 *   actorItems(actor)           iterable of the actor's embedded items
 *   createItems(actor, data[])  creates embedded items, returns the created
 *   updateItem(item, patch)
 *   deleteItems(actor, ids[])
 *   readBuild(actor, spec)      the build report ({ actor }) or null
 *   getProperty(doc, path)
 *   findInPack(pack, name)      optional: the id of the entry of that name in a
 *                               compendium pack (any case), or null
 *   fromCompendiumMany(pack, ids) optional: those entries of a pack as plain
 *                               objects, in one fetch
 *   onBuilding(name)            optional: told once, before the first item is
 *                               made (the GM's notice that Foundry may ask)
 *   answerPrompts(names)        optional: start answering pf2e's choice
 *                               prompts with an option of one of these names;
 *                               returns a function that stops it
 *   isHolder()                  optional: whether this browser still holds the
 *                               link; a character's build stops when it doesn't
 */
export function createCharacterApplier(deps) {
  // A build can take a minute. When the link moves to another GM's browser
  // part-way, that one is sent the same command: this one stops before its
  // next write, or both would make the same items (#1766).
  const held = { ...deps };
  for (const write of ["createActor", "updateActor", "createItems", "updateItem", "deleteItems"]) {
    held[write] = async (...args) => {
      if (deps.isHolder?.() === false) throw new Stopped();
      return deps[write](...args);
    };
  }
  const { actors, getActor, createActor, updateActor, fromCompendium, actorItems, createItems, updateItem, deleteItems, readBuild, getProperty } = held;

  /** Names a pack was searched for and does not have, for this session. */
  const notIn = new Set();

  /** A looked-up row's compendium reference, from the system's own packs
   *  (the lookup packs of that type only, never every pack in the world). */
  async function lookUp(spec) {
    const given = [spec.name, ...(Array.isArray(spec.also) ? spec.also : [])]
      .filter((n) => typeof n === "string" && n.trim() && n.length <= 200).slice(0, 3);
    const names = [...new Set([...given, ...given.map(baseName)])].filter(Boolean);
    for (const name of names) {
      for (const pack of LOOKUP_PACKS[spec.type] ?? []) {
        const key = `${pack}\u0000${String(name).trim().toLowerCase()}`;
        if (notIn.has(key)) continue;
        let id = null;
        let failed = false;
        try { id = await deps.findInPack?.(pack, name); } catch { failed = true; }
        if (typeof id === "string" && ID_RE.test(id)) return { pack, id };
        if (!failed && id === null) notIn.add(key); // a failed search is tried again
      }
    }
    return null;
  }

  /** The class's one ChoiceSet (a rogue's racket) answered with the sheet's
   *  subclass, found by name among the class features, so Foundry need not ask
   *  (D370). Anything less certain (no subclass, no match, more than one choice
   *  on the class) is left for Foundry to ask the GM. */
  async function answerSubclass(spec, data) {
    if (spec.type !== "class" || typeof spec.subclass !== "string" || !spec.subclass.trim()) return;
    const rules = Array.isArray(data.system?.rules) ? data.system.rules : [];
    const choices = rules.filter((r) => isObj(r) && r.key === "ChoiceSet" && typeof r.flag === "string" && r.flag);
    if (choices.length !== 1) return;
    let id = null;
    try { id = await deps.findInPack?.(SUBCLASS_PACK, spec.subclass, { prefix: true }); } catch { id = null; }
    if (typeof id !== "string" || !ID_RE.test(id)) return;
    const flags = data.flags ?? (data.flags = {});
    const pf2e = flags.pf2e ?? (flags.pf2e = {});
    pf2e.rulesSelections = { ...(pf2e.rulesSelections ?? {}), [choices[0].flag]: `Compendium.${SUBCLASS_PACK}.Item.${id}` };
  }

  const ref = (actor, extra) => ({ document_id: actor.id, uuid: actor.uuid ?? `Actor.${actor.id}`, ...extra });
  const itemList = (actor) => Array.from(actorItems(actor) ?? []);
  const sourceOf = (item) => {
    const s = getProperty(item, "_stats.compendiumSource");
    return typeof s === "string" && s.includes(".Item.") ? s.split(".Item.")[1] : null;
  };

  function findByCommand(id) { for (const a of actors()) if (qb(a)?.command === id) return a; return null; }
  function findByLink(link) { for (const a of actors()) if (qb(a)?.link === link) return a; return null; }

  /** Every compendium entry the specs name, fetched a pack at a time: one
   *  `getDocument` costs seconds on a pf2e world and a character names twenty
   *  or more, while one `getDocuments({_id__in})` per pack takes about as long
   *  as one (#1443: 135 s one by one, 2.7 s by pack). A pack that fails is
   *  left to the single fetch. */
  async function prefetch(specs) {
    const cache = new Map();
    if (typeof deps.fromCompendiumMany !== "function") return cache;
    const byPack = new Map();
    for (const s of specs) {
      if (!s.compendium) continue;
      const ids = byPack.get(s.compendium.pack) ?? new Set();
      ids.add(s.compendium.id);
      byPack.set(s.compendium.pack, ids);
    }
    await Promise.all([...byPack].map(async ([pack, ids]) => {
      let docs = [];
      try { docs = await deps.fromCompendiumMany(pack, [...ids]); } catch { docs = []; }
      for (const d of Array.isArray(docs) ? docs : []) if (isObj(d) && typeof d._id === "string") cache.set(`${pack}.${d._id}`, d);
    }));
    return cache;
  }

  async function itemData(spec, cache) {
    if (spec.compendium) {
      let base = cache?.get(`${spec.compendium.pack}.${spec.compendium.id}`) ?? null;
      if (!base) {
        try { base = await fromCompendium(spec.compendium.pack, spec.compendium.id); } catch { base = null; }
      }
      if (!isObj(base)) return null; // not in this world: skipped, and reported
      // The world's own compendium entry is trusted (the NPC push's rule): copy
      // it whole except identity, placement, ownership and bookkeeping.
      const { _id, folder, ownership, _stats, sort, ...rest } = base; // eslint-disable-line no-unused-vars
      const data = { ...rest, flags: { ...(rest.flags ?? {}), [FLAG_SCOPE]: { row: spec.row } } };
      data.system = { ...(data.system ?? {}), ...spec.overlay };
      if (spec.overlay.equipped) data.system.equipped = { ...(rest.system?.equipped ?? {}), ...spec.overlay.equipped };
      if (spec.overlay.runes) data.system.runes = { ...(rest.system?.runes ?? {}), ...spec.overlay.runes };
      return data;
    }
    const sys = spec.type === "lore" ? { proficient: spec.overlay.proficient ?? { value: 1 } } : { quantity: spec.overlay.quantity ?? 1, ...(spec.overlay.equipped ? { equipped: spec.overlay.equipped } : {}) };
    return { name: spec.name, type: spec.type, system: sys, flags: { [FLAG_SCOPE]: { row: spec.row } } };
  }

  /** The item of *actor* a spec is: ours by row; else a lore of that name, or
   *  one without our row from the same compendium entry (updated, never
   *  stamped). */
  function findItem(items, spec) {
    const byRow = items.find((i) => qb(i)?.row === spec.row);
    if (byRow) return byRow;
    if (spec.type === "lore") return items.find((i) => i.type === "lore" && i.name === spec.name) ?? null;
    if (spec.compendium) {
      // Never the party ledger's item (#1464): that one is the ledger's to manage.
      const hit = items.find((i) => (spec.lookup === true || i.type === spec.type) && !qb(i)?.row && !qb(i)?.loot && sourceOf(i) === spec.compendium.id);
      if (hit) return hit;
    }
    return null;
  }

  async function ensureEntry(actor, kind, sc, state) {
    if (state.entries[kind]) return state.entries[kind];
    const items = itemList(actor);
    let entry = items.find((i) => i.type === "spellcastingEntry" && qb(i)?.entry === kind);
    if (!entry && kind === "main" && sc) {
      entry = items.find((i) => i.type === "spellcastingEntry" && !qb(i)?.entry && i.system?.tradition?.value === sc.tradition && i.system?.prepared?.value === sc.prepared);
    }
    if (!entry) {
      const system = kind === "focus"
        ? { tradition: { value: sc?.tradition ?? "arcane" }, prepared: { value: "focus" }, ability: { value: sc?.ability ?? "cha" }, proficiency: { value: sc?.proficiency ?? 1 } }
        : { tradition: { value: sc.tradition }, prepared: { value: sc.prepared }, ability: { value: sc.ability }, proficiency: { value: sc.proficiency }, slots: Object.fromEntries(Object.entries(sc.slots).map(([k, v]) => [k, sc.prepared === "prepared" ? { max: v.max, prepared: [] } : { max: v.max, value: v.max }])) };
      const [made] = await createItems(actor, [{ name: kind === "focus" ? "Focus Spells" : sc.name, type: "spellcastingEntry", system, flags: { [FLAG_SCOPE]: { entry: kind } } }]);
      entry = made;
    }
    state.entries[kind] = entry;
    return entry;
  }

  /** The names the sheet chose (the subclass, its feats and class features),
   *  for answering pf2e's questions while this payload is applied (D370). */
  function answersOf(payload) {
    return (Array.isArray(payload.answers) ? payload.answers : [])
      .filter((n) => typeof n === "string" && n.trim() && n.length <= 100)
      .slice(0, 100);
  }

  /** Create or reconcile the items of a payload on *actor*. */
  async function reconcile(actor, payload, { create, name }) {
    // While this runs, a pf2e question whose option matches one of the sheet's
    // names is answered with it; anything else is left for the GM (D370).
    let stop = null;
    try { stop = deps.answerPrompts?.(answersOf(payload)) ?? null; } catch { stop = null; }
    try {
      return await reconcileItems(actor, payload, { create, name });
    } finally {
      try { if (typeof stop === "function") stop(); } catch { /* never worth failing over */ }
    }
  }

  async function reconcileItems(actor, payload, { create, name }) {
    // Said once, and only when something will be made: that is when pf2e may
    // stop to ask the GM a question (D370; #1447: not on an unchanged send).
    let told = false;
    const tell = () => { if (!told) { told = true; try { deps.onBuilding?.(name); } catch { /* a notice is never worth failing over */ } } };
    const specs = (Array.isArray(payload.items) ? payload.items : []).map(checkItem);
    if (specs.length > ITEMS_MAX) throw new Refused("invalid", "Too many items.");
    const keep = Array.isArray(payload.keep) ? payload.keep.filter((k) => typeof k === "string").slice(0, ITEMS_MAX) : [];
    const sc = checkSpellcasting(payload.spellcasting);
    const counts = { created: 0, updated: 0, deleted: 0, skipped: 0 };
    const missing = [];
    const state = { entries: {} };
    const resuming = !create && qb(actor)?.building === true;
    // Names first (the indexes are in memory: milliseconds), then every entry
    // in one fetch per pack, before anything is made.
    for (const spec of specs) {
      if (spec.compendium || spec.lookup !== true) continue;
      spec.compendium = await lookUp(spec);
      if (!spec.compendium) spec.notFound = true;
    }
    const cache = await prefetch(specs);
    const order = (s) => (SINGLES.includes(s.type) ? 0 : s.type === "feat" ? 1 : s.type === "spell" ? 3 : 2);
    const prepared = {};
    // The class, ancestry, heritage, background and deity are made one at a
    // time, in order: each can grant items the rest are matched against, and
    // pf2e took longer to make them in one call than one by one (#1443).
    // Everything else new goes in one call, and spells in a second: one
    // actor preparation instead of twenty (235 s one by one, 71 s so).
    const batch = [];
    const spells = [];
    for (const spec of [...specs].sort((a, b) => order(a) - order(b))) {
      const items = itemList(actor);
      const found = findItem(items, spec);
      // One class, one ancestry: a different one already there is the GM's
      // to change in Foundry, not something to stack a second beside.
      if (!found && SINGLES.includes(spec.type) && items.some((i) => i.type === spec.type)) { counts.skipped += 1; continue; }
      if (!found && spec.notFound && spec.type !== "equipment") {
        // Not in Foundry's compendium either: reported by name, not made.
        counts.skipped += 1;
        if (missing.length < MISSING_MAX) missing.push(spec.name.slice(0, 100));
        continue;
      }
      if (found) {
        if (PLAY_ITEMS.includes(found.type)) continue; // the pull owns their counts
        const patch = {};
        if (spec.overlay.location) patch["system.location"] = spec.overlay.location;
        if (spec.overlay.quantity !== undefined) patch["system.quantity"] = spec.overlay.quantity;
        if (spec.overlay.proficient) patch["system.proficient.value"] = spec.overlay.proficient.value;
        if (spec.overlay.equipped) patch["system.equipped"] = { ...(found.system?.equipped ?? {}), ...spec.overlay.equipped };
        for (const [rk, rv] of Object.entries(spec.overlay.runes ?? {})) if (found.system?.runes?.[rk] !== rv) patch[`system.runes.${rk}`] = rv;
        if (Object.keys(patch).length) { await updateItem(found, patch); counts.updated += 1; }
        // Half-made, with its spells there but not yet in their slots (#1766).
        if (resuming && sc && spec.type === "spell" && spec.entry !== "focus" && spec.prepared && isInt(spec.rank) && spec.rank >= 1 && spec.rank <= 10) {
          await ensureEntry(actor, "main", sc, state);
          (prepared[spec.rank] ??= []).push(found.id);
        }
        continue;
      }
      const data = await itemData(spec, cache);
      if (!data) { counts.skipped += 1; continue; }
      await answerSubclass(spec, data);
      if (SINGLES.includes(spec.type)) {
        tell();
        await createItems(actor, [data]);
        counts.created += 1;
      } else if (spec.type === "spell") {
        spells.push({ spec, data });
      } else {
        batch.push(data);
      }
    }
    if (batch.length) {
      tell();
      await createItems(actor, batch);
      counts.created += batch.length;
    }
    const placed = [];
    for (const { spec, data } of spells) {
      const entry = await ensureEntry(actor, spec.entry === "focus" ? "focus" : "main", sc, state);
      if (!entry) { counts.skipped += 1; continue; }
      data.system = { ...(data.system ?? {}), location: { value: entry.id } };
      placed.push({ spec, data });
    }
    if (placed.length) {
      tell();
      // Foundry answers the created documents in the order they were given.
      const made = (await createItems(actor, placed.map((p) => p.data))) ?? [];
      counts.created += placed.length;
      placed.forEach(({ spec }, n) => {
        const doc = made[n];
        if (doc && spec.prepared && isInt(spec.rank) && spec.rank >= 1 && spec.rank <= 10) (prepared[spec.rank] ??= []).push(doc.id);
      });
    }
    if (Object.keys(prepared).length && state.entries.main) {
      const patch = {};
      for (const [rank, ids] of Object.entries(prepared)) patch[`system.slots.slot${rank}.prepared`] = ids.map((id) => ({ id }));
      await updateItem(state.entries.main, patch);
    }
    // Only an item this module made, whose row left the sheet, is removed.
    const gone = itemList(actor).filter((i) => qb(i)?.row && !keep.includes(qb(i).row)).map((i) => i.id);
    if (gone.length && !create) { await deleteItems(actor, gone); counts.deleted = gone.length; }
    return { counts, missing };
  }

  function resultFor(actor, extra, spec) {
    const out = ref(actor, extra);
    try {
      const b = spec ? readBuild(actor, spec) : null;
      // The result frame is under the transport cap too: a read-back that
      // would not fit is left out (the next report carries it).
      if (b && new TextEncoder().encode(JSON.stringify(b)).length < BUILD_RESULT_BYTES) out.build = b;
    } catch { /* a missing read-back is fine */ }
    return out;
  }

  async function create(id, payload) {
    const doc = payload.document;
    if (!isObj(doc) || typeof doc.name !== "string" || !doc.name.trim() || doc.name.length > 200) throw new Refused("invalid", "The document has no name.");
    if (doc.type !== "character") throw new Refused("not_allowed", "Only character actors are made here.");
    const link = doc.flags?.[FLAG_SCOPE]?.link;
    if (typeof link !== "string" || !link) throw new Refused("invalid", "The document has no link.");
    const patch = checkSystem(doc.system, true);
    // Already there: made by this command, or by a send that never finished.
    // It is brought to the payload like any update, so an actor left
    // half-made gets the rest (#1766).
    const prior = findByCommand(id) ?? findByLink(link);
    if (prior) {
      if (prior.type !== "character") throw new Refused("not_allowed", "That actor isn't a character.");
      const manual = prior.system?.build?.attributes?.manual === true;
      await updateActor(prior, { name: doc.name, ...checkSystem(doc.system, manual) });
      const { counts, missing } = await reconcile(prior, payload, { create: false, name: doc.name });
      if (qb(prior)?.building === true) await finish(prior, payload);
      return { ...resultFor(prior, { duplicate: true, created: false, from_compendium: false }, payload.read), items: counts, missing };
    }
    const system = {};
    for (const [path, value] of Object.entries(patch)) {
      const keys = path.split(".");
      let node = system;
      keys.slice(1, -1).forEach((k) => { node = node[k] ??= {}; });
      node[keys.at(-1)] = value;
    }
    const actor = await createActor({ name: doc.name, type: "character", system, flags: { [FLAG_SCOPE]: { link, command: id, building: true } } });
    if (!actor) throw new Refused("foundry_error", NOT_MADE);
    const { counts, missing } = await reconcile(actor, payload, { create: true, name: doc.name });
    await finish(actor, payload);
    return { ...resultFor(actor, { duplicate: false, created: true, from_compendium: false }, payload.read), items: counts, missing };
  }

  /** The last step of making an actor: where play starts, and the end of its
   *  `building` flag. Only an actor still carrying the flag gets this, so one
   *  that has been played is never healed by a send. */
  async function finish(actor, payload) {
    const init = isObj(payload.play_init) ? payload.play_init : {};
    const start = { [`flags.${FLAG_SCOPE}.building`]: false };
    if (isInt(init.hero) && init.hero >= 0 && init.hero <= 3) start["system.resources.heroPoints.value"] = init.hero;
    if (isInt(init.focus) && init.focus >= 0 && init.focus <= 3) start["system.resources.focus.value"] = init.focus;
    const max = actor.system?.attributes?.hp?.max;
    if (init.full_hp === true && isInt(max) && max > 0) start["system.attributes.hp.value"] = max;
    await updateActor(actor, start);
  }

  async function update(id, payload) {
    const doc = payload.document;
    if (typeof payload.document_id !== "string" || !ID_RE.test(payload.document_id)) throw new Refused("invalid", "The update has no document id.");
    if (!isObj(doc) || typeof doc.name !== "string" || !doc.name.trim() || doc.name.length > 200) throw new Refused("invalid", "The document has no name.");
    const link = doc.flags?.[FLAG_SCOPE]?.link;
    if (typeof link !== "string" || !link) throw new Refused("invalid", "The document has no link.");
    let target = getActor(payload.document_id) ?? findByLink(link);
    if (!target) return create(id, { ...payload, document: { ...doc, type: "character" }, play_init: undefined });
    if (target.type !== "character") throw new Refused("not_allowed", "That actor isn't a character.");
    const ours = Boolean(qb(target)?.link);
    if (!ours && payload.adopt !== true) throw new Refused("not_allowed", "Wayside Table didn't make that actor.");
    const manual = target.system?.build?.attributes?.manual === true;
    const patch = { name: doc.name, ...checkSystem(doc.system, manual && ours) };
    // Adopted (the first-link choice said so): it gets our link flag, nothing else.
    if (!ours) patch[`flags.${FLAG_SCOPE}.link`] = link;
    await updateActor(target, patch);
    const { counts, missing } = await reconcile(target, payload, { create: false, name: doc.name });
    if (qb(target)?.building === true) await finish(target, {});
    return { ...resultFor(target, { duplicate: false, created: false, from_compendium: false }, payload.read), items: counts, missing };
  }

  async function setPlay(payload, id) {
    // The server drops a reset whose session is over before it sends; one it
    // marks stale is ignored here all the same.
    if (payload.stale === true) throw new Refused("invalid", "That reset is out of date.");
    if (typeof payload.document_id !== "string" || !ID_RE.test(payload.document_id)) throw new Refused("invalid", "The command has no document id.");
    const values = payload.values;
    // #1464: a portrait alone, or the party ledger's change alone, is a
    // set_play with no values.
    const picture = payload.picture;
    const ledger = payload.ledger === undefined ? undefined : checkLedger(payload.ledger);
    const least = picture === undefined && ledger === undefined ? 1 : 0;
    if (!Array.isArray(values) || values.length < least || values.length > PLAY_PATHS.length) throw new Refused("invalid", "The play values are malformed.");
    const patch = {};
    for (const v of values) {
      if (!isObj(v) || !PLAY_PATHS.includes(v.path)) throw new Refused("not_allowed", "Wayside Table can't write that part of play state.");
      if (!(isInt(v.value) && v.value >= 0 && v.value <= 3)) throw new Refused("invalid", "A play value is malformed.");
      patch[v.path] = v.value;
    }
    if (picture !== undefined) {
      // Only the portrait and the token's picture, and only a picture link this
      // module would take on an NPC (https, or this Wayside Table's own link).
      if (!isObj(picture) || Object.keys(picture).some((k) => k !== "img") || !imgAllowed(picture.img, deps.origin)) {
        throw new Refused("invalid", "The picture isn't allowed.");
      }
      patch.img = picture.img;
      patch["prototypeToken.texture.src"] = picture.img;
    }
    const target = getActor(payload.document_id);
    if (!target) throw new Refused("invalid", "That actor isn't in this world.");
    if (target.type !== "character") throw new Refused("not_allowed", "That actor isn't a character.");
    // A portrait goes only to an actor Wayside Table made or adopted (its link flag).
    // An actor the GM linked by hand has no flag until something is sent with
    // `adopt`: it gets our link flag, as an update's does (#1765).
    if (picture !== undefined && !qb(target)?.link) {
      if (payload.adopt !== true || typeof payload.link !== "string" || !payload.link) throw new Refused("not_allowed", "Wayside Table didn't make that actor.");
      patch[`flags.${FLAG_SCOPE}.link`] = payload.link;
    }
    if (Object.keys(patch).length) await updateActor(target, patch);
    // The party ledger (#1464): coins by the difference, and only the items
    // carrying the ledger's flag.
    const moved = ledger === undefined ? {} : await (ledgerApplier ??= createLedger(deps)).apply(target, ledger, id);
    return { ...ref(target, { duplicate: false, created: false, from_compendium: false }), ...moved };
  }
  let ledgerApplier = null;

  // A dnd5e character (#1399) has its own applier: no prompts to answer, but
  // features and hit points to grant by hand.
  let dnd5e = null;
  // A Honey Heist character (#1528): plain values and a biography, no items.
  let honeyheist = null;

  return {
    async run(id, kind, payload) {
      if (kind === "set_play") return setPlay(payload, id);
      if (payload.read !== undefined && !checkSpec(payload.read)) throw new Refused("invalid", "The read request is malformed.");
      if (payload?.system === "dnd5e") {
        dnd5e ??= createDnd5eApplier(held);
        return dnd5e.run(id, kind, payload);
      }
      if (payload?.system === "honeyheist") {
        honeyheist ??= createHoneyHeistApplier(held);
        return honeyheist.run(id, kind, payload);
      }
      if (payload?.system !== undefined && payload.system !== "pf2e") throw new Refused("not_allowed", "Wayside Table doesn't support that game system's characters.");
      return kind === "create_character" ? create(id, payload) : update(id, payload);
    },
  };
}
