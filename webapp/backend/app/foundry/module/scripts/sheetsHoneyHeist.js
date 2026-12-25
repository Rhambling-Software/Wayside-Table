// Applying a Honey Heist `create_character` / `update_character` (#1528).
// Contract: docs/design/foundry-honeyheist.md. No Foundry globals in here: the
// world is reached through the same injected functions as the pf2e applier in
// sheets.js, which hands a payload whose `system` is "honeyheist" to this one.
//
// The system (honey-heist, MIT) has one actor type, `character`, and its data
// is plain: whole numbers and keys from its own choice lists. There are no
// items to look up and nothing to grant. The one thing that is not a plain
// value is the biography: a send appends the bear's relationships under a
// "Relationships" heading after whatever the GM wrote, and replaces the section
// a send made before. Everything above the heading is left as it is.
//
// The payload is trusted no further than its allow-lists, as in sheets.js.

import { Refused, FLAG_SCOPE } from "./apply.js";
import { BUILD_RESULT_BYTES, NOT_MADE } from "./sheets.js";

const ID_RE = /^[A-Za-z0-9]{1,64}$/;
const DESCRIPTORS = ["rookie", "washed-up", "retired", "unhinged", "slick", "incompetent"];
const BEAR_TYPES = ["grizzly", "polar", "panda", "black", "sun", "honey-badger"];
const ROLES = ["muscle", "brains", "driver", "hacker", "thief", "face"];
const HATS = ["tribly", "top", "bowler", "flat-cap", "cowboy", "fez", "crown"];
const DISGUISE = ["colour", "top", "pattern", "bottom", "accessory"];
export const SECTION_MAX = 20000;

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const isInt = (v) => Number.isInteger(v);
const qb = (doc) => doc?.flags?.[FLAG_SCOPE] ?? null;
const oneOf = (list) => (v) => v === "" || list.includes(v);

function leaves(obj, prefix = "", out = []) {
  for (const [k, v] of Object.entries(obj)) {
    const p = prefix ? `${prefix}.${k}` : k;
    if (isObj(v)) leaves(v, p, out);
    else out.push([p, v]);
  }
  return out;
}

const CHECKS = {
  "stats.bear": (v) => isInt(v) && v >= 0 && v <= 6,
  "stats.criminal": (v) => isInt(v) && v >= 0 && v <= 6,
  descriptor: oneOf(DESCRIPTORS),
  "bear-type": oneOf(BEAR_TYPES),
  role: oneOf(ROLES),
  hat: oneOf([...HATS, "roll-twice"]),
  hat2a: oneOf(HATS),
  hat2b: oneOf(HATS),
  ...Object.fromEntries(DISGUISE.map((k) => [`disguise.${k}`, (v) => isInt(v) && v >= 0 && v <= 6])),
};

/** The system data of a Honey Heist document, checked leaf by leaf; a patch of
 *  dotted paths. Throws Refused for anything off the list. */
export function checkSystemHH(system) {
  if (system === undefined) return {};
  if (!isObj(system)) throw new Refused("invalid", "The document's system data is malformed.");
  const patch = {};
  for (const [path, value] of leaves(system)) {
    const check = Object.hasOwn(CHECKS, path) ? CHECKS[path] : null;
    if (!check) throw new Refused("not_allowed", "Wayside Table can't write that part of an actor.");
    if (!check(value)) throw new Refused("invalid", "A value of the character is malformed.");
    patch[`system.${path}`] = value;
  }
  return patch;
}

const HEADING_RE = /<h[1-6][^>]*>\s*Relationships\s*<\/h[1-6]>/i;

/** The biography without its Relationships section: from the heading on, and
 *  the whitespace before it. No heading, no change. */
export function stripRelationships(text) {
  const found = HEADING_RE.exec(text);
  return found ? text.slice(0, found.index).trimEnd() : text;
}

/** The section of a payload, checked: "" or the heading and a list, in the
 *  four tags the server writes and no others. Throws Refused. */
export function checkSection(biography) {
  if (biography === undefined) return null;
  const section = isObj(biography) ? biography.relationships : undefined;
  if (typeof section !== "string" || section.length > SECTION_MAX) throw new Refused("invalid", "The biography is malformed.");
  if (section.replace(/<\/?(?:h2|ul|li|strong)>/g, "").includes("<")) throw new Refused("invalid", "The biography is malformed.");
  return section;
}

/** What the biography becomes: the GM's own text, then the section. */
export function withRelationships(current, section) {
  return stripRelationships(typeof current === "string" ? current : "") + section;
}

/**
 * The Honey Heist applier. deps are sheets.js's (actors, getActor,
 * createActor, updateActor, readBuild, getProperty).
 */
export function createHoneyHeistApplier(deps) {
  const { actors, getActor, createActor, updateActor, readBuild, getProperty } = deps;
  function findByCommand(id) { for (const a of actors()) if (qb(a)?.command === id) return a; return null; }
  function findByLink(link) { for (const a of actors()) if (qb(a)?.link === link) return a; return null; }

  function resultFor(actor, extra, spec) {
    const out = { document_id: actor.id, uuid: actor.uuid ?? `Actor.${actor.id}`, ...extra, missing: [], other_edition: [] };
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
    const patch = checkSystemHH(doc.system);
    const section = checkSection(payload.biography);
    const prior = findByCommand(id) ?? findByLink(link);
    if (prior) {
      // Already there: brought to the payload, like any update (#1766).
      if (prior.type !== "character") throw new Refused("not_allowed", "That actor isn't a character.");
      await updateActor(prior, { name: doc.name, ...patch, ...biographyPatch(prior, section) });
      return resultFor(prior, { duplicate: true, created: false, from_compendium: false }, payload.read);
    }
    const system = {};
    for (const [path, value] of Object.entries(patch)) {
      const keys = path.split(".");
      let node = system;
      keys.slice(1, -1).forEach((k) => { node = node[k] ??= {}; });
      node[keys.at(-1)] = value;
    }
    if (section) system.biography = section;
    const actor = await createActor({ name: doc.name, type: "character", system, flags: { [FLAG_SCOPE]: { link, command: id } } });
    if (!actor) throw new Refused("foundry_error", NOT_MADE);
    return resultFor(actor, { duplicate: false, created: true, from_compendium: false }, payload.read);
  }

  function biographyPatch(target, section) {
    if (section === null) return {};
    const current = getProperty(target, "system.biography");
    const next = withRelationships(current, section);
    return next === (typeof current === "string" ? current : "") ? {} : { "system.biography": next };
  }

  async function update(id, payload) {
    const doc = payload.document;
    if (typeof payload.document_id !== "string" || !ID_RE.test(payload.document_id)) throw new Refused("invalid", "The update has no document id.");
    const link = checkDoc(doc);
    const target = getActor(payload.document_id) ?? findByLink(link);
    if (!target) return create(id, { ...payload, document: { ...doc, type: "character" } });
    if (target.type !== "character") throw new Refused("not_allowed", "That actor isn't a character.");
    const ours = Boolean(qb(target)?.link);
    if (!ours && payload.adopt !== true) throw new Refused("not_allowed", "Wayside Table didn't make that actor.");
    const patch = { name: doc.name, ...checkSystemHH(doc.system), ...biographyPatch(target, checkSection(payload.biography)) };
    if (!ours) patch[`flags.${FLAG_SCOPE}.link`] = link;
    await updateActor(target, patch);
    return resultFor(target, { duplicate: false, created: false, from_compendium: false }, payload.read);
  }

  return {
    run(id, kind, payload) {
      return kind === "create_character" ? create(id, payload) : update(id, payload);
    },
  };
}
