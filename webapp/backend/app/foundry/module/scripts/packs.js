// Quest Board — finding a compendium entry by name (#1399, rc1 live check).
//
// pack.getIndex() lists {_id, name, type, ...} for every entry: since Foundry
// 13 the default index already carries an item's `type`. Asking for
// `{ fields: ["type"] }` makes Foundry rebuild the index from every document
// in the pack, which took 44–50 s on dnd5e's equipment24 the first time in a
// session, so it is never asked for. An entry whose type the index lacks is
// checked by fetching that one document.

const norm = (s) => String(s ?? "").replace(/[’‘]/g, "'").trim().toLowerCase();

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
  const index = await pack.getIndex();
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
