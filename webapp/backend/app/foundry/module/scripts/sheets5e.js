// Applying a dnd5e `create_character` / `update_character` (#1399).
// Contract: docs/design/foundry-dnd5e.md, sections 5 to 7. No Foundry globals
// in here: the world is reached through the same injected functions as the
// pf2e applier in sheets.js, which hands a payload whose `system` is "dnd5e"
// to this one.
//
// What differs from pf2e (measured on dnd5e 6.0.6): a class made with
// createEmbeddedDocuments runs no Advancement, so it asks nothing and grants
// nothing. This applier writes the class's HitPoints advancement value and
// creates the features its ItemGrant advancements name (and the subclass's,
// species' and background's), stamped with `flags.dnd5e.advancementOrigin` as
// dnd5e does. It never runs the AdvancementManager.
//
// The payload is trusted no further than its allow-lists, as in sheets.js.

import { Refused, FLAG_SCOPE } from "./apply.js";
import { baseName, ITEMS_MAX, MISSING_MAX, BUILD_RESULT_BYTES, NOT_MADE } from "./sheets.js";

const ID_RE = /^[A-Za-z0-9]{1,64}$/;
const PACK_RE = /^[a-z0-9_-]+\.[a-z0-9_-]+$/i;
const UUID_RE = /^Compendium\.([a-z0-9_-]+\.[a-z0-9_-]+)\.Item\.([A-Za-z0-9]{1,64})$/i;
const ABILITIES = ["str", "dex", "con", "int", "wis", "cha"];
const SKILLS = ["acr", "ani", "arc", "ath", "dec", "his", "ins", "itm", "inv", "med", "nat", "prc", "prf", "per", "rel", "slt", "ste", "sur"];
const SIZES = ["tiny", "sm", "med", "lg", "huge", "grg"];
const WEAPONS = ["sim", "mar"];
const ARMOR = ["lgt", "med", "hvy", "shl"];
const SPEC_TYPES = ["race", "background", "feat", "spell", "item"];
const SINGLES = ["race", "background"];
export const GEAR = ["weapon", "equipment", "consumable", "tool", "loot", "container"];
const PLAY_ITEMS = ["consumable"];
export const RULES = ["2024", "2014"];
export const FEATURES_MAX = 120;

/** Where a row with no compendium reference is looked up by name (D371): the
 *  campaign's rules edition's packs first, then the other's. `types` is the
 *  item type an entry of that pack must have (a pack such as origins24 holds
 *  species, backgrounds and their features side by side). */
export const LOOKUP_PACKS_5E = Object.freeze({
  class: { types: ["class"], 2024: ["dnd5e.classes24"], 2014: ["dnd5e.classes"] },
  subclass: { types: ["subclass"], 2024: ["dnd5e.classes24"], 2014: ["dnd5e.subclasses"] },
  race: { types: ["race"], 2024: ["dnd5e.origins24"], 2014: ["dnd5e.races"] },
  background: { types: ["background"], 2024: ["dnd5e.origins24"], 2014: ["dnd5e.backgrounds"] },
  feat: { types: ["feat"], 2024: ["dnd5e.feats24"], 2014: [] },
  spell: { types: ["spell"], 2024: ["dnd5e.spells24"], 2014: ["dnd5e.spells"] },
  item: { types: GEAR, 2024: ["dnd5e.equipment24"], 2014: ["dnd5e.items"] },
});

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const isInt = (v) => Number.isInteger(v);
const qb = (doc) => doc?.flags?.[FLAG_SCOPE] ?? null;

function leaves(obj, prefix = "", out = []) {
  for (const [k, v] of Object.entries(obj)) {
    const p = prefix ? `${prefix}.${k}` : k;
    if (isObj(v)) leaves(v, p, out);
    else out.push([p, v]);
  }
  return out;
}

const codes = (v, allowed) => Array.isArray(v) && v.length <= allowed.length && v.every((x) => allowed.includes(x));

/** The system data of a dnd5e document, checked leaf by leaf; a patch of
 *  dotted paths. Throws Refused for anything off the list. */
export function checkSystem5e(system) {
  if (system === undefined) return {};
  if (!isObj(system)) throw new Refused("invalid", "The document's system data is malformed.");
  const patch = {};
  for (const [path, value] of leaves(system)) {
    let m = /^abilities\.([a-z]+)\.(value|proficient)$/.exec(path);
    let ok = false;
    if (m && ABILITIES.includes(m[1])) {
      ok = m[2] === "value" ? isInt(value) && value >= 1 && value <= 30 : value === 0 || value === 1;
    } else if ((m = /^skills\.([a-z]+)\.value$/.exec(path)) && SKILLS.includes(m[1])) {
      ok = [0, 0.5, 1, 2].includes(value);
    } else if (path === "traits.size") ok = SIZES.includes(value);
    else if (path === "traits.languages.value") ok = Array.isArray(value) && value.length <= 50 && value.every((x) => typeof x === "string" && /^[a-z0-9-]{1,40}$/.test(x));
    else if (path === "traits.languages.custom") ok = typeof value === "string" && value.length <= 1000;
    else if (path === "traits.weaponProf.value") ok = codes(value, WEAPONS);
    else if (path === "traits.armorProf.value") ok = codes(value, ARMOR);
    else if (path === "attributes.spellcasting") ok = ABILITIES.includes(value);
    else throw new Refused("not_allowed", "Wayside Table can't write that part of an actor.");
    if (!ok) throw new Refused("invalid", "A value of the character is malformed.");
    patch[`system.${path}`] = value;
  }
  return patch;
}

function checkRef(comp) {
  if (comp === null || comp === undefined) return null;
  if (!isObj(comp) || !PACK_RE.test(String(comp.pack)) || !ID_RE.test(String(comp.id))) throw new Refused("invalid", "A compendium reference is malformed.");
  return { pack: comp.pack, id: comp.id };
}

const checkName = (n) => {
  if (typeof n !== "string" || !n.trim() || n.length > 200) throw new Refused("invalid", "An item has no name.");
  return n;
};

/** One item spec of a dnd5e payload, checked. Throws Refused. */
export function checkItem5e(it) {
  if (!isObj(it)) throw new Refused("invalid", "An item is malformed.");
  if (typeof it.row !== "string" || it.row.length < 1 || it.row.length > 80) throw new Refused("invalid", "An item has no row.");
  if (!SPEC_TYPES.includes(it.type)) throw new Refused("not_allowed", "That kind of item isn't allowed.");
  checkName(it.name);
  const compendium = checkRef(it.compendium);
  if (!compendium && it.lookup !== true) throw new Refused("invalid", "That item needs a compendium reference.");
  const overlay = {};
  if (it.system !== undefined) {
    if (!isObj(it.system) || it.type !== "item") throw new Refused("invalid", "An item's data is malformed.");
    for (const [k, v] of Object.entries(it.system)) {
      if (k === "quantity" && isInt(v) && v >= 0 && v <= 100000) overlay.quantity = v;
      else if ((k === "equipped" || k === "attuned") && typeof v === "boolean") overlay[k] = v;
      else throw new Refused("not_allowed", "Wayside Table can't write that part of an item.");
    }
  }
  let spell = null;
  if (it.spell !== undefined) {
    if (it.type !== "spell" || !isObj(it.spell) || !["spell", "pact"].includes(it.spell.method) || ![0, 1, 2].includes(it.spell.prepared)) throw new Refused("invalid", "A spell is malformed.");
    spell = { method: it.spell.method, prepared: it.spell.prepared };
  }
  return { row: it.row, type: it.type, name: it.name, compendium, lookup: it.lookup === true, overlay, spell };
}

/** The class spec of a dnd5e payload, checked, or null. */
export function checkClass5e(c) {
  if (c === null || c === undefined) return null;
  if (!isObj(c) || typeof c.row !== "string" || !c.row || c.row.length > 80) throw new Refused("invalid", "The class is malformed.");
  checkName(c.name);
  const compendium = checkRef(c.compendium);
  if (!compendium && c.lookup !== true) throw new Refused("invalid", "The class needs a compendium reference.");
  if (!(isInt(c.levels) && c.levels >= 1 && c.levels <= 20)) throw new Refused("invalid", "The class's level is malformed.");
  const hp = {};
  for (const [k, v] of Object.entries(isObj(c.hp) ? c.hp : {})) {
    if (!/^(?:[1-9]|1[0-9]|20)$/.test(k) || !(v === "max" || v === "avg" || (isInt(v) && v >= 1 && v <= 12))) throw new Refused("invalid", "The class's hit points are malformed.");
    hp[k] = v;
  }
  const hpDefault = Array.isArray(c.hp_default) ? c.hp_default.filter((lv) => isInt(lv) && hp[lv] === "avg") : [];
  const subclass = c.subclass === undefined || c.subclass === null ? null : checkName(c.subclass);
  return { row: c.row, type: "class", name: c.name, compendium, lookup: c.lookup === true, levels: c.levels, hp, hpDefault, subclass };
}

/** What an update must leave as Foundry has it (#1770): the sheet knows only
 *  the weapon and armor groups and whole proficiency, so a longsword on its own
 *  and a skill at half are Foundry's to keep. */
export function keepFoundrys(patch, system) {
  for (const [key, known] of [["weaponProf", WEAPONS], ["armorProf", ARMOR]]) {
    const path = `system.traits.${key}.value`;
    if (!Array.isArray(patch[path])) continue;
    const held = system?.traits?.[key]?.value;
    // A Set on a live actor, an array in its source.
    const others = held && typeof held !== "string" && typeof held[Symbol.iterator] === "function" ? [...held].filter((c) => typeof c === "string" && !known.includes(c)) : [];
    patch[path] = [...patch[path], ...others];
  }
  for (const skill of SKILLS) {
    if (patch[`system.skills.${skill}.value`] === 0 && system?.skills?.[skill]?.value === 0.5) delete patch[`system.skills.${skill}.value`];
  }
  return patch;
}

/** Advancements of a document's data, as `[id, advancement]`, whatever form
 *  the system keeps them in (6.x: an object keyed by id). */
export function advancementsOf(data) {
  const adv = data?.system?.advancement;
  if (Array.isArray(adv)) return adv.filter(isObj).map((a) => [String(a._id ?? ""), a]).filter(([id]) => ID_RE.test(id));
  if (isObj(adv)) return Object.entries(adv).filter(([id, a]) => ID_RE.test(id) && isObj(a));
  return [];
}

/** The compendium entries an ItemGrant names up to *level*, non-optional
 *  ones only: `[{ advId, pack, id, uuid }]`. */
export function grantsOf(data, level) {
  const out = [];
  for (const [advId, a] of advancementsOf(data)) {
    if (a.type !== "ItemGrant") continue;
    const at = isInt(a.level) ? a.level : 0;
    if (at > level || a.configuration?.optional === true) continue;
    for (const entry of Array.isArray(a.configuration?.items) ? a.configuration.items : []) {
      const uuid = typeof entry === "string" ? entry : entry?.uuid;
      if (!isObj(entry) ? false : entry.optional === true) continue;
      const m = UUID_RE.exec(String(uuid ?? ""));
      if (m) out.push({ advId, pack: m[1], id: m[2], uuid: m[0] });
    }
  }
  return out;
}

/**
 * The dnd5e applier. deps are sheets.js's (actors, getActor, createActor,
 * updateActor, fromCompendium, fromCompendiumMany, actorItems, createItems,
 * updateItem, deleteItems, readBuild, getProperty, findInPack, onBuilding).
 */
export function createDnd5eApplier(deps) {
  const { actors, getActor, createActor, updateActor, fromCompendium, actorItems, createItems, updateItem, deleteItems, readBuild, getProperty } = deps;
  const itemList = (actor) => Array.from(actorItems(actor) ?? []);
  const sourceOf = (item) => {
    const s = getProperty(item, "_stats.compendiumSource") ?? getProperty(item, "flags.dnd5e.sourceId") ?? getProperty(item, "flags.core.sourceId");
    return typeof s === "string" && s.includes(".Item.") ? s.split(".Item.")[1] : null;
  };
  const norm = (s) => String(s ?? "").replace(/[’‘]/g, "'").trim().toLowerCase();
  /** A spell dnd5e added for a feature that casts it (Favored Enemy's Hunter's Mark). */
  const cached = (item) => Boolean(getProperty(item, "flags.dnd5e.cachedFor"));
  function findByCommand(id) { for (const a of actors()) if (qb(a)?.command === id) return a; return null; }
  function findByLink(link) { for (const a of actors()) if (qb(a)?.link === link) return a; return null; }

  /** Names a pack was searched for and does not have, for this session (rc3
   *  live check: an item picked up in Foundry was searched for on every send). */
  const notIn = new Set();

  /** `{ pack, id, other }` for a name, the edition's packs first. Only the
   *  lookup packs of that kind are searched, never every pack in the world. */
  async function lookUp(kind, name, rules) {
    const spec = LOOKUP_PACKS_5E[kind];
    if (!spec) return null;
    const other = rules === "2014" ? "2024" : "2014";
    const names = [...new Set([name, baseName(name)])].filter(Boolean);
    for (const [edition, isOther] of [[rules, false], [other, true]]) {
      for (const n of names) {
        for (const pack of spec[edition] ?? []) {
          const key = `${pack}\u0000${kind}\u0000${norm(n)}`;
          if (notIn.has(key)) continue;
          let id = null;
          let failed = false;
          try { id = await deps.findInPack?.(pack, n, { type: spec.types }); } catch { failed = true; }
          if (typeof id === "string" && ID_RE.test(id)) return { pack, id, other: isOther };
          if (!failed && id === null) notIn.add(key); // a failed search is tried again next time
        }
      }
    }
    return null;
  }

  /** The item types a row of *kind* may already be on the actor as. */
  const TYPES_OF = { item: GEAR, spell: ["spell"], feat: ["feat"], race: ["race"], background: ["background"] };

  /** An item the actor already has for this row: made for it by an earlier
   *  send (the row flag), or one of the same name and type that Wayside Table
   *  didn't make (picked up in Foundry, then brought onto the sheet). Such a
   *  row needs no compendium at all. Never the ledger's item, never a feature's
   *  spell for anything but a spell row. */
  function existingFor(items, spec) {
    const byRow = items.find((i) => qb(i)?.row === spec.row);
    if (byRow) return byRow;
    const types = TYPES_OF[spec.type];
    if (!types) return null;
    return items.find((i) => !qb(i)?.row && !qb(i)?.loot && types.includes(i.type) && norm(i.name) === norm(spec.name) && (spec.type === "spell" || !cached(i))) ?? null;
  }

  async function fetchMany(refs) {
    const cache = new Map();
    const byPack = new Map();
    for (const r of refs) {
      if (!r) continue;
      const ids = byPack.get(r.pack) ?? new Set();
      ids.add(r.id);
      byPack.set(r.pack, ids);
    }
    await Promise.all([...byPack].map(async ([pack, ids]) => {
      let docs = [];
      if (typeof deps.fromCompendiumMany === "function") {
        try { docs = await deps.fromCompendiumMany(pack, [...ids]); } catch { docs = []; }
      }
      for (const d of Array.isArray(docs) ? docs : []) if (isObj(d) && typeof d._id === "string") cache.set(`${pack}.${d._id}`, d);
      for (const id of ids) {
        if (cache.has(`${pack}.${id}`)) continue;
        let d = null;
        try { d = await fromCompendium(pack, id); } catch { d = null; }
        if (isObj(d)) cache.set(`${pack}.${id}`, d);
      }
    }));
    return cache;
  }

  /** A compendium entry as item data for the actor: everything but identity,
   *  placement, ownership and bookkeeping (the NPC push's rule), with where it
   *  came from kept, as dnd5e keeps it. */
  function fromDoc(base, pack, extraFlags) {
    const { _id, folder, ownership, _stats, sort, ...rest } = base; // eslint-disable-line no-unused-vars
    const uuid = `Compendium.${pack}.Item.${_id}`;
    return {
      ...rest,
      system: structuredClone(rest.system ?? {}),
      _stats: { compendiumSource: uuid },
      flags: { ...(rest.flags ?? {}), ...extraFlags, dnd5e: { ...(rest.flags?.dnd5e ?? {}), ...(extraFlags.dnd5e ?? {}), sourceId: uuid } },
    };
  }

  function findItem(items, spec) {
    const byRow = items.find((i) => qb(i)?.row === spec.row);
    if (byRow) return byRow;
    if (spec.compendium) {
      // Never the party ledger's item (#1464): that one is the ledger's to manage.
      // A spell a feature casts counts (rc1 live check: Hunter's Mark twice).
      const hit = items.find((i) => !qb(i)?.row && !qb(i)?.loot && sourceOf(i) === spec.compendium.id && (spec.type === "spell" || !cached(i)));
      if (hit) return hit;
    }
    if (spec.type === "spell") {
      // A spell the actor has by name: made by hand, an earlier send's, or one
      // a feature casts (Favored Enemy's Hunter's Mark), which is matched, not
      // made a second time, and left to its feature.
      return items.find((i) => i.type === "spell" && !qb(i)?.row && norm(i.name) === norm(spec.name)) ?? null;
    }
    // Gear or a feat Foundry already has by name and type (picked up there,
    // then brought onto the sheet): matched, never made a second time (rc3).
    if (!spec.compendium) return existingFor(items, spec);
    return null;
  }

  /** Create the features an owner item's ItemGrant advancements name up to
   *  *level* that the actor does not have yet, stamped with their origin. */
  async function grant(actor, owner, doc, level, counts) {
    const want = grantsOf(doc, level).slice(0, FEATURES_MAX);
    if (!want.length) return;
    const have = new Set(itemList(actor).map(sourceOf).filter(Boolean));
    const todo = want.filter((g) => !have.has(g.id));
    if (!todo.length) return;
    const cache = await fetchMany(todo);
    const data = [];
    for (const g of todo) {
      const base = cache.get(`${g.pack}.${g.id}`);
      if (!isObj(base) || have.has(g.id)) continue;
      have.add(g.id);
      data.push(fromDoc(base, g.pack, { dnd5e: { advancementOrigin: `${owner.id}.${g.advId}` } }));
    }
    if (data.length) { await createItems(actor, data); counts.created += data.length; }
  }

  async function reconcile(actor, payload, { create, name }) {
    let told = false;
    const tell = () => { if (!told) { told = true; try { deps.onBuilding?.(name); } catch { /* never worth failing over */ } } };
    const rules = RULES.includes(payload.rules) ? payload.rules : "2024";
    const specs = (Array.isArray(payload.items) ? payload.items : []).map(checkItem5e);
    if (specs.length > ITEMS_MAX) throw new Refused("invalid", "Too many items.");
    const cls = checkClass5e(payload.class);
    const keep = Array.isArray(payload.keep) ? payload.keep.filter((k) => typeof k === "string").slice(0, ITEMS_MAX) : [];
    const counts = { created: 0, updated: 0, deleted: 0, skipped: 0 };
    const missing = [];
    const otherEdition = [];
    let multiclass = false;
    const hpKept = [];
    const miss = (n) => { counts.skipped += 1; if (missing.length < MISSING_MAX) missing.push(n.slice(0, 100)); };

    // Names first, then every entry in one fetch per pack (#1443).
    const lookups = [...specs, ...(cls ? [cls] : [])];
    const before = itemList(actor);
    for (const spec of lookups) {
      if (spec.compendium || !spec.lookup) continue;
      // An item the actor already holds for this row needs no lookup (rc3).
      if (spec.type !== "class" && existingFor(before, spec)) continue;
      const hit = await lookUp(spec.type, spec.name, rules);
      if (hit) {
        spec.compendium = { pack: hit.pack, id: hit.id };
        if (hit.other && otherEdition.length < MISSING_MAX) otherEdition.push(spec.name.slice(0, 100));
      } else spec.notFound = true;
    }
    let subRef = null;
    if (cls?.subclass) {
      const hit = await lookUp("subclass", cls.subclass, rules);
      if (hit) {
        subRef = { pack: hit.pack, id: hit.id };
        if (hit.other && otherEdition.length < MISSING_MAX) otherEdition.push(cls.subclass.slice(0, 100));
      }
    }
    const cache = await fetchMany([...lookups.map((s) => s.compendium), subRef]);
    const docOf = (ref) => (ref ? cache.get(`${ref.pack}.${ref.id}`) ?? null : null);

    // Species and background, one at a time, each with what it grants.
    for (const spec of specs.filter((s) => SINGLES.includes(s.type))) {
      const items = itemList(actor);
      if (findItem(items, spec)) continue;
      if (items.some((i) => i.type === spec.type)) { counts.skipped += 1; continue; } // kept: never a second
      const base = docOf(spec.compendium);
      if (!base) { miss(spec.name); continue; }
      tell();
      const [made] = (await createItems(actor, [fromDoc(base, spec.compendium.pack, { [FLAG_SCOPE]: { row: spec.row } })])) ?? [];
      counts.created += 1;
      if (made) await grant(actor, made, base, 0, counts);
    }

    // The class: its level, its hit points, its features, its subclass.
    let classItem = null;
    let classLevel = cls?.levels;
    if (cls) {
      const items = itemList(actor);
      const base = docOf(cls.compendium);
      classItem = items.find((i) => qb(i)?.row === cls.row)
        ?? items.find((i) => i.type === "class" && cls.compendium && sourceOf(i) === cls.compendium.id)
        ?? items.find((i) => i.type === "class" && norm(i.name) === norm(cls.name))
        ?? null;
      const hpEntry = base ? advancementsOf(base).find(([, a]) => a.type === "HitPoints") : null;
      if (!classItem && items.some((i) => i.type === "class")) {
        counts.skipped += 1; // a different class is the GM's to change in Foundry
      } else if (!classItem && !base) {
        miss(cls.name);
      } else if (!classItem) {
        tell();
        const data = fromDoc(base, cls.compendium.pack, { [FLAG_SCOPE]: { row: cls.row } });
        data.system.levels = cls.levels;
        if (hpEntry) {
          if (Array.isArray(data.system.advancement)) {
            data.system.advancement = data.system.advancement.map((a) => (a?._id === hpEntry[0] ? { ...a, value: { ...cls.hp } } : a));
          } else {
            data.system.advancement[hpEntry[0]] = { ...data.system.advancement[hpEntry[0]], value: { ...cls.hp } };
          }
        }
        [classItem] = (await createItems(actor, [data])) ?? [];
        counts.created += 1;
      } else if (items.filter((i) => i.type === "class").length > 1) {
        // The sheet has one class and the actor's whole level (#1770): how the
        // levels are shared between classes is Foundry's to say.
        multiclass = true;
        classLevel = isInt(classItem.system?.levels) ? classItem.system.levels : 0;
      } else {
        const patch = {};
        if (classItem.system?.levels !== cls.levels) patch["system.levels"] = cls.levels;
        if (hpEntry && !Array.isArray(classItem.system?.advancement)) {
          const hp = { ...cls.hp };
          // A level the sheet has no hit points for: a roll made in Foundry stays.
          const held = classItem.system?.advancement?.[hpEntry[0]]?.value;
          for (const lv of cls.hpDefault) {
            if (isInt(held?.[lv]) && held[lv] > 0) { hp[lv] = held[lv]; hpKept.push(lv); }
          }
          patch[`system.advancement.${hpEntry[0]}.value`] = hp;
        }
        if (Object.keys(patch).length) { await updateItem(classItem, patch); counts.updated += 1; }
      }
      if (classItem && base) {
        await grant(actor, classItem, base, classLevel, counts);
        const ident = classItem.system?.identifier ?? base.system?.identifier;
        const subBase = docOf(subRef);
        const subAt = advancementsOf(base).find(([, a]) => a.type === "Subclass")?.[1]?.level;
        const hasSub = itemList(actor).some((i) => i.type === "subclass" && (!ident || i.system?.classIdentifier === ident));
        if (cls.subclass && !hasSub && (!isInt(subAt) || subAt <= classLevel)) {
          if (!subBase) miss(cls.subclass);
          else {
            tell();
            const [sub] = (await createItems(actor, [fromDoc(subBase, subRef.pack, {})])) ?? [];
            counts.created += 1;
            if (sub) await grant(actor, sub, subBase, classLevel, counts);
          }
        } else if (hasSub) {
          const sub = itemList(actor).find((i) => i.type === "subclass" && (!ident || i.system?.classIdentifier === ident));
          if (sub && subBase && sourceOf(sub) === subRef.id) await grant(actor, sub, subBase, classLevel, counts);
        }
      }
    }
    const classIdent = classItem?.system?.identifier ?? null;

    // Feats and gear in one call, spells in a second.
    const batch = [];
    const spells = [];
    for (const spec of specs.filter((s) => !SINGLES.includes(s.type))) {
      const items = itemList(actor);
      const found = findItem(items, spec);
      if (found) {
        if (PLAY_ITEMS.includes(found.type)) continue; // the pull owns their counts
        if (cached(found)) continue; // a feature's spell: the feature manages it
        const patch = {};
        for (const k of ["quantity", "equipped", "attuned"]) if (spec.overlay[k] !== undefined && found.system?.[k] !== spec.overlay[k]) patch[`system.${k}`] = spec.overlay[k];
        if (spec.spell) {
          if (found.system?.method !== spec.spell.method) patch["system.method"] = spec.spell.method;
          if (found.system?.prepared !== spec.spell.prepared) patch["system.prepared"] = spec.spell.prepared;
        }
        if (Object.keys(patch).length) { await updateItem(found, patch); counts.updated += 1; }
        continue;
      }
      const base = docOf(spec.compendium);
      if (!base) {
        if (spec.type === "item") {
          // Gear Foundry doesn't have: made as loot of that name, so it is carried.
          batch.push({ name: spec.name, type: "loot", system: { quantity: spec.overlay.quantity ?? 1 }, flags: { [FLAG_SCOPE]: { row: spec.row } } });
        } else miss(spec.name);
        continue;
      }
      const data = fromDoc(base, spec.compendium.pack, { [FLAG_SCOPE]: { row: spec.row } });
      Object.assign(data.system, spec.overlay);
      if (spec.spell) {
        data.system.method = spec.spell.method;
        data.system.prepared = spec.spell.prepared;
        if (classIdent) data.system.sourceClass = classIdent;
        spells.push(data);
      } else batch.push(data);
    }
    for (const list of [batch, spells]) {
      if (!list.length) continue;
      tell();
      await createItems(actor, list);
      counts.created += list.length;
    }
    // Only an item this module made, whose row left the sheet, is removed.
    const gone = itemList(actor).filter((i) => qb(i)?.row && !keep.includes(qb(i).row)).map((i) => i.id);
    if (gone.length && !create) { await deleteItems(actor, gone); counts.deleted = gone.length; }
    return { items: counts, missing, other_edition: otherEdition, ...(multiclass ? { multiclass } : {}), ...(hpKept.length ? { hp_kept: hpKept } : {}) };
  }

  function resultFor(actor, extra, spec) {
    const out = { document_id: actor.id, uuid: actor.uuid ?? `Actor.${actor.id}`, ...extra };
    try {
      const b = spec ? readBuild(actor, spec) : null;
      if (b && new TextEncoder().encode(JSON.stringify(b)).length < BUILD_RESULT_BYTES) out.build = b;
    } catch { /* a missing read-back is fine */ }
    return out;
  }

  function checkDoc(doc) {
    if (!isObj(doc) || typeof doc.name !== "string" || !doc.name.trim() || doc.name.length > 200) throw new Refused("invalid", "The document has no name.");
    const link = doc.flags?.[FLAG_SCOPE]?.link;
    if (typeof link !== "string" || !link) throw new Refused("invalid", "The document has no link.");
    return link;
  }

  async function create(id, payload) {
    const doc = payload.document;
    const link = checkDoc(doc);
    if (doc.type !== "character") throw new Refused("not_allowed", "Only character actors are made here.");
    const patch = checkSystem5e(doc.system);
    const prior = findByCommand(id) ?? findByLink(link);
    if (prior) {
      // Already there, perhaps half-made: brought to the payload (#1766).
      if (prior.type !== "character") throw new Refused("not_allowed", "That actor isn't a character.");
      await updateActor(prior, { name: doc.name, ...keepFoundrys(patch, prior.system) });
      const done = await reconcile(prior, payload, { create: false, name: doc.name });
      const actor = qb(prior)?.building === true ? await finish(prior, payload) : prior;
      return { ...resultFor(actor, { duplicate: true, created: false, from_compendium: false }, payload.read), ...done };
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
    const done = await reconcile(actor, payload, { create: true, name: doc.name });
    const fresh = await finish(actor, payload);
    return { ...resultFor(fresh, { duplicate: false, created: true, from_compendium: false }, payload.read), ...done };
  }

  /** The last step of making an actor: where play starts, and the end of its
   *  `building` flag. Only an actor still carrying the flag gets this, so one
   *  that has been played is never healed by a send. */
  async function finish(actor, payload) {
    const init = isObj(payload.play_init) ? payload.play_init : {};
    const start = { [`flags.${FLAG_SCOPE}.building`]: false };
    const fresh = getActor(actor.id) ?? actor;
    const max = fresh.system?.attributes?.hp?.max;
    if (init.full_hp === true && isInt(max) && max > 0) start["system.attributes.hp.value"] = max;
    if (init.full_slots === true) {
      // Every slot level the class gives, and a warlock's pact slots, full.
      for (const [key, slot] of Object.entries(fresh.system?.spells ?? {})) {
        if (!/^(spell[1-9]|pact)$/.test(key) || !isObj(slot)) continue;
        if (isInt(slot.max) && slot.max > 0 && slot.value !== slot.max) start[`system.spells.${key}.value`] = slot.max;
      }
    }
    if (typeof init.inspiration === "boolean") start["system.attributes.inspiration"] = init.inspiration;
    await updateActor(fresh, start);
    return fresh;
  }

  async function update(id, payload) {
    const doc = payload.document;
    if (typeof payload.document_id !== "string" || !ID_RE.test(payload.document_id)) throw new Refused("invalid", "The update has no document id.");
    const link = checkDoc(doc);
    const target = getActor(payload.document_id) ?? findByLink(link);
    if (!target) return create(id, { ...payload, document: { ...doc, type: "character" }, play_init: undefined });
    if (target.type !== "character") throw new Refused("not_allowed", "That actor isn't a character.");
    const ours = Boolean(qb(target)?.link);
    if (!ours && payload.adopt !== true) throw new Refused("not_allowed", "Wayside Table didn't make that actor.");
    const patch = { name: doc.name, ...keepFoundrys(checkSystem5e(doc.system), target.system) };
    if (!ours) patch[`flags.${FLAG_SCOPE}.link`] = link;
    await updateActor(target, patch);
    const done = await reconcile(target, payload, { create: false, name: doc.name });
    if (qb(target)?.building === true) await finish(target, {});
    return { ...resultFor(target, { duplicate: false, created: false, from_compendium: false }, payload.read), ...done };
  }

  return {
    run(id, kind, payload) {
      return kind === "create_character" ? create(id, payload) : update(id, payload);
    },
  };
}
