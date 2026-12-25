// The party ledger's part of a linked character (#1464, D373, D374).
// Contract: docs/design/foundry-sync.md, section 3. No Foundry globals in
// here: the world is reached through injected functions.
//
// Foundry is the source of truth. A ledger command carries *changes*: coins
// to add or take away (never a total), and the ledger's items for this
// character. Only items carrying Wayside Table's ledger flag
// (`flags.quest-board.loot`) are ever removed; nothing else on the actor is
// touched, except that an item the GM added to the ledger from Foundry is
// given the flag.
//
// A command can arrive twice: its answer may be lost and the server sends it
// again, to a browser that has been reloaded since. What it did is therefore
// remembered in the world, not here: the actor keeps the ids of the last
// commands whose coins moved, and an item the last one that changed its count.

import { Refused, FLAG_SCOPE } from "./apply.js";

const ID_RE = /^[A-Za-z0-9]{1,64}$/;
const ENTRY_RE = /^[0-9a-f-]{36}$/;
const PACK_RE = /^[a-z0-9_-]+\.[a-z0-9_-]+$/i;
export const LOOT_MAX = 100;
export const COIN_MAX = 10_000_000;
export const COIN_RATES = Object.freeze({
  pf2e: Object.freeze({ pp: 1000, gp: 100, sp: 10, cp: 1 }),
  dnd5e: Object.freeze({ pp: 1000, gp: 100, ep: 50, sp: 10, cp: 1 }),
});
/** How many commands an actor remembers. One is with Foundry at a time. */
export const APPLIED_MAX = 20;
const APPLIED = `flags.${FLAG_SCOPE}.ledger`;
const FALLBACK_TYPES = { pf2e: ["equipment", "treasure"], dnd5e: ["loot"] };

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const isInt = (v) => Number.isInteger(v);

/** The ledger part of a payload, checked, or a Refused. */
export function checkLedger(ledger) {
  if (!isObj(ledger)) throw new Refused("invalid", "The ledger change is malformed.");
  const rates = COIN_RATES[ledger.system];
  if (!rates) throw new Refused("not_allowed", "Wayside Table doesn't support that game system's coins.");
  const out = { system: ledger.system, coins: null, loot: null };
  if (ledger.coins !== undefined) {
    if (!isObj(ledger.coins)) throw new Refused("invalid", "The coins are malformed.");
    const coins = {};
    for (const [k, v] of Object.entries(ledger.coins)) {
      if (!(k in rates) || !isInt(v) || Math.abs(v) > COIN_MAX) throw new Refused("invalid", "The coins are malformed.");
      if (v !== 0) coins[k] = v;
    }
    out.coins = coins;
  }
  if (ledger.loot !== undefined) {
    const loot = ledger.loot;
    if (!isObj(loot) || !Array.isArray(loot.entries) || loot.entries.length > LOOT_MAX) throw new Refused("invalid", "The ledger items are malformed.");
    const packs = Array.isArray(loot.packs) ? loot.packs : [];
    if (packs.length > 4 || !packs.every((p) => typeof p === "string" && PACK_RE.test(p))) throw new Refused("invalid", "The ledger items are malformed.");
    if (!FALLBACK_TYPES[ledger.system].includes(loot.fallback_type)) throw new Refused("invalid", "The ledger items are malformed.");
    const entries = loot.entries.map((e) => {
      if (!isObj(e) || typeof e.entry !== "string" || !ENTRY_RE.test(e.entry)) throw new Refused("invalid", "A ledger item is malformed.");
      if (typeof e.name !== "string" || !e.name.trim() || e.name.length > 200) throw new Refused("invalid", "A ledger item is malformed.");
      if (!isInt(e.qty) || e.qty < 1 || e.qty > 99_999) throw new Refused("invalid", "A ledger item is malformed.");
      if (e.item_id != null && !(typeof e.item_id === "string" && ID_RE.test(e.item_id))) throw new Refused("invalid", "A ledger item is malformed.");
      const delta = e.qty_delta ?? 0;
      if (!isInt(delta) || Math.abs(delta) > 99_999) throw new Refused("invalid", "A ledger item is malformed.");
      return { entry: e.entry, name: e.name.trim(), qty: e.qty, item_id: e.item_id ?? null, qty_delta: delta };
    });
    out.loot = { entries, packs: [...packs], fallback_type: loot.fallback_type };
  }
  return out;
}

const value = (coins, rates) => Object.entries(rates).reduce((t, [k, r]) => t + (coins[k] ?? 0) * r, 0);

/** *current* coins changed by *delta*, making change where a coin runs out:
 *  larger coins are broken first, and only if they don't cover it is the
 *  whole purse counted out again. Null when there isn't enough. */
export function applyCoins(current, delta, rates) {
  const next = {};
  for (const k of Object.keys(rates)) next[k] = (isInt(current?.[k]) ? current[k] : 0) + (delta?.[k] ?? 0);
  const total = value(next, rates);
  if (total < 0) return null;
  const order = Object.keys(rates).sort((a, b) => rates[a] - rates[b]);
  for (const d of order) {
    for (const big of order.filter((x) => rates[x] > rates[d])) {
      if (next[d] >= 0) break;
      if (next[big] <= 0) continue;
      const k = Math.min(next[big], Math.ceil((-next[d] * rates[d]) / rates[big]));
      next[big] -= k;
      next[d] += (k * rates[big]) / rates[d];
    }
  }
  if (Object.values(next).some((n) => n < 0)) {
    // Smaller coins have to pay: the purse is counted out again, largest first.
    let left = total;
    for (const d of [...order].reverse()) {
      if (d === "ep") { next[d] = 0; continue; }
      next[d] = Math.floor(left / rates[d]);
      left -= next[d] * rates[d];
    }
  }
  return next;
}

/**
 * deps:
 *   actorItems(actor), createItems(actor, data[]), updateItem(item, patch),
 *   deleteItems(actor, ids), updateActor(actor, patch), fromCompendium(pack, id),
 *   findInPack(pack, name), getProperty(doc, path),
 *   addCoins(actor, coins), removeCoins(actor, coins) → bool (pf2e's own)
 */
export function createLedger(deps) {
  const { actorItems, createItems, updateItem, deleteItems, updateActor, fromCompendium, getProperty } = deps;
  const qb = (i) => i?.flags?.[FLAG_SCOPE] ?? null;
  const itemList = (actor) => { const list = actorItems(actor); return list?.contents ?? Array.from(list ?? []); };

  const applied = (actor) => { const ids = qb(actor)?.ledger; return Array.isArray(ids) ? ids : []; };

  async function coins(actor, system, delta, id) {
    const entries = Object.entries(delta);
    if (!entries.length) return {};
    if (applied(actor).includes(id)) return delta; // moved the first time it came
    const remember = { [APPLIED]: [...applied(actor), id].slice(-APPLIED_MAX) };
    if (system === "pf2e") {
      const take = Object.fromEntries(entries.filter(([, v]) => v < 0).map(([k, v]) => [k, -v]));
      const give = Object.fromEntries(entries.filter(([, v]) => v > 0));
      if (typeof deps.removeCoins !== "function" || typeof deps.addCoins !== "function") throw new Refused("not_allowed", "This world can't change coins.");
      // Taken first, so a purse that can't pay changes nothing.
      if (Object.keys(take).length && !(await deps.removeCoins(actor, take))) throw new Refused("invalid", "Not enough coins.");
      if (Object.keys(give).length) {
        try {
          await deps.addCoins(actor, give);
        } catch (err) {
          // Neither half happened: what was taken goes back.
          if (Object.keys(take).length) await deps.addCoins(actor, take);
          throw err;
        }
      }
      // pf2e keeps its coins as items, so this can't be part of the same write.
      // The coins have moved: a failure here must not be told as theirs.
      try { await updateActor(actor, remember); } catch { /* only a resend would miss it */ }
      return delta;
    }
    const rates = COIN_RATES[system];
    const current = getProperty(actor, "system.currency") ?? {};
    const next = applyCoins(current, delta, rates);
    if (!next) throw new Refused("invalid", "Not enough coins.");
    const patch = {};
    for (const [k, n] of Object.entries(next)) if (n !== (current[k] ?? 0)) patch[`system.currency.${k}`] = n;
    // One write: the coins and the memory of them land together or not at all.
    await updateActor(actor, { ...patch, ...remember });
    return delta;
  }

  async function itemData(entry, loot) {
    let data = null;
    for (const pack of loot.packs) {
      let id = null;
      try { id = await deps.findInPack?.(pack, entry.name); } catch { id = null; }
      if (!id) continue;
      try { data = await fromCompendium(pack, id); } catch { data = null; }
      if (data) break;
    }
    if (!data) data = { name: entry.name, type: loot.fallback_type, system: {} };
    const { _id, ...rest } = data;
    void _id;
    // Only the ledger flag: never a build row, never another module's.
    return {
      ...rest,
      flags: { ...(rest.flags ?? {}), [FLAG_SCOPE]: { loot: entry.entry } },
      system: { ...(rest.system ?? {}), quantity: entry.qty },
    };
  }

  /** Each part is tried on its own: `items` holds only what is really there,
   *  so the server sends the rest again and nothing twice. */
  async function items(actor, loot, id) {
    const list = itemList(actor);
    const wanted = new Set(loot.entries.map((e) => e.entry));
    const byFlag = new Map(list.filter((i) => qb(i)?.loot).map((i) => [qb(i).loot, i]));
    const gone = list.filter((i) => qb(i)?.loot && !wanted.has(qb(i).loot)).map((i) => i.id);
    const out = { items: {}, created: 0, removed: 0 };
    const attempt = async (fn) => { try { await fn(); } catch { out.error = true; } };
    if (gone.length) await attempt(async () => { await deleteItems(actor, gone); out.removed = gone.length; });
    const create = [];
    for (const e of loot.entries) {
      const flagged = byFlag.get(e.entry) ?? null;
      // Foundry's own item, added to the ledger by the GM: it becomes the
      // ledger's (the flag), nothing else about it changes.
      const item = flagged ?? (e.item_id ? list.find((i) => i.id === e.item_id && !qb(i)?.row && !qb(i)?.loot) : null) ?? null;
      if (!item) { create.push(e); continue; }
      const patch = {};
      if (!flagged) patch[`flags.${FLAG_SCOPE}.loot`] = e.entry;
      if (e.qty_delta && qb(item)?.ledger !== id) {
        patch["system.quantity"] = Math.max(1, (isInt(item.system?.quantity) ? item.system.quantity : 1) + e.qty_delta);
        patch[APPLIED] = id;
      }
      await attempt(async () => {
        if (Object.keys(patch).length) await updateItem(item, patch);
        out.items[e.entry] = item.id;
      });
    }
    if (create.length) {
      await attempt(async () => {
        const data = [];
        for (const e of create) data.push(await itemData(e, loot));
        const docs = (await createItems(actor, data)) ?? [];
        create.forEach((e, i) => {
          if (docs[i]?.id) { out.items[e.entry] = docs[i].id; out.created += 1; } else out.error = true;
        });
      });
    }
    return out;
  }

  return {
    /** Apply a checked ledger change to *actor*, once for each command *id*:
     *  `{coins, loot}` for the result. */
    async apply(actor, ledger, id) {
      const out = {};
      if (ledger.coins) out.coins = await coins(actor, ledger.system, ledger.coins, id);
      if (ledger.loot) {
        // Once the coins have moved, the answer must say so: an item that
        // fails is reported, not thrown, or the coins would be counted twice.
        try { out.loot = await items(actor, ledger.loot, id); } catch { out.loot = { items: {}, error: true }; }
      }
      return out;
    },
  };
}
