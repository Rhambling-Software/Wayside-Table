// Wayside Table — finding a compendium entry by name (#1399, rc1 live check).
//
// pack.getIndex() lists {_id, name, type, ...} for every entry: since Foundry
// 13 the default index already carries an item's `type`. Asking for
// `{ fields: ["type"] }` makes Foundry rebuild the index from every document
// in the pack, which took 44–50 s on dnd5e's equipment24 the first time in a
// session, so it is never asked for. An entry whose type the index lacks is
// checked by fetching that one document.

const norm = (s) => String(s ?? "").replace(/[’‘]/g, "'").trim().toLowerCase();

// Even the default index of a big pack (dnd5e's equipment24) took about 54 s
// the first time in a Foundry session (rc2 live check), so the lookup packs
// are warmed in the background once the world is ready (warmPacks). One
// promise per pack per session: a send that arrives while a pack is warming
// waits for the same load instead of starting another. A load that fails is
// forgotten, so the next lookup tries again.
const loading = new WeakMap();

/** The pack's index, loaded at most once per session. */
export function packIndex(pack) {
  let p = loading.get(pack);
  if (!p) {
    p = Promise.resolve()
      .then(() => pack.getIndex())
      .catch((err) => {
        loading.delete(pack);
        throw err;
      });
    loading.set(pack, p);
  }
  return p;
}

/** The pack ids a system's character lookups use, each once, in order. */
export function lookupPackIds(system, { pf2e = {}, pf2eSubclass = null, dnd5e = {} } = {}) {
  const out = [];
  const add = (id) => {
    if (typeof id === "string" && id && !out.includes(id)) out.push(id);
  };
  if (system === "pf2e") {
    for (const ids of Object.values(pf2e)) for (const id of ids ?? []) add(id);
    add(pf2eSubclass);
  } else if (system === "dnd5e") {
    // The 2024 packs first: Wayside Table's own 5e content is the 2024 rules.
    for (const edition of ["2024", "2014"]) for (const spec of Object.values(dnd5e)) for (const id of spec?.[edition] ?? []) add(id);
  }
  return out;
}

/**
 * Load each pack's index in the background, one at a time, yielding between
 * them so the world stays responsive. Never throws: a pack that fails is
 * skipped (and is tried again by the lookup that needs it).
 */
export async function warmPacks(ids, getPack, { pause = (ms) => new Promise((r) => setTimeout(r, ms)), gapMs = 250 } = {}) {
  let warmed = 0;
  for (const id of ids ?? []) {
    let pack = null;
    try { pack = getPack(id); } catch { pack = null; }
    if (!pack) continue;
    try {
      await packIndex(pack);
      warmed += 1;
    } catch {
      // the lookup that needs it tries again
    }
    await pause(gapMs);
  }
  return warmed;
}

/**
 * The id of the entry in *pack* named *name*, or null. A name matches in any
 * case and with either apostrophe; the first match wins. With
 * `{ prefix: true }`, an entry whose name starts with the name and a space
 * also matches ("Thief Racket" for a subclass "Thief"), an exact name first.
 * With `{ type }`, only an entry of that item type (or one of those) counts.
 */
export async function findInPack(pack, name, opts = {}) {
  if (!pack) return null;
  const want = norm(name);
  const types = opts.type ? [].concat(opts.type) : null;
  const index = await packIndex(pack);
  const typeOf = async (e) => {
    if (e.type !== undefined) return e.type;
    try {
      return (await pack.getDocument(e._id))?.type;
    } catch {
      return undefined;
    }
  };
  const ok = async (e) => !types || types.includes(await typeOf(e));
  for (const e of index) if (norm(e.name) === want && (await ok(e))) return e._id;
  if (opts.prefix) for (const e of index) if (norm(e.name).startsWith(`${want} `) && (await ok(e))) return e._id;
  return null;
}
