// The world's player characters, sent to Wayside Table on request (#8).
// Contract: docs/design/foundry-members.md, "The socket". No Foundry globals in
// here: the world is reached through injected functions, so the tests drive
// every path with fakes.
//
// The module reads only the paths the server sent, only after checking their
// shape, only on the holder, and never logs a name, an owner or a value.

export const PATH_RE = /^[A-Za-z][A-Za-z0-9_.]{0,99}$/;
export const KEY_RE = /^[A-Za-z][A-Za-z0-9_]{0,39}$/;
export const MAX_FIELDS = 20;
export const MAX_ACTORS = 50;
export const MAX_FRAME_BYTES = 64 * 1024;
// Headroom under the transport cap for the envelope and any rounding.
export const FRAME_BUDGET = MAX_FRAME_BYTES - 1024;
export const VALUE_MAX = 200;
export const ID_MAX = 64;
export const NAME_MAX = 200;
export const OWNER_MAX = 100;
export const OWNERS_MAX = 10;
// An actor's portrait: a path or URL, sent as text (#1428). The server decides
// whether it may fetch it; the module only caps it.
export const IMG_MAX = 300;
export const MAX_USERS = 50;
export const USER_NAME_MAX = 100;
const USER_ID_RE = /^[A-Za-z0-9]{1,64}$/;

/** A Foundry user id as a plain string, or undefined (never a UUID). */
export function userId(value) {
  return typeof value === "string" && USER_ID_RE.test(value) ? value : undefined;
}

const NONE = 0; // Foundry's CONST.DOCUMENT_OWNERSHIP_LEVELS.NONE
const OWNER = 3; // ... OWNER

const bytes = (text) => new TextEncoder().encode(text).length;

/** The request's fields if every one passes the shape check, else null. */
export function checkFields(fields) {
  if (!Array.isArray(fields) || fields.length === 0 || fields.length > MAX_FIELDS) return null;
  const out = [];
  for (const f of fields) {
    if (!f || typeof f.key !== "string" || typeof f.path !== "string") return null;
    if (!KEY_RE.test(f.key) || !PATH_RE.test(f.path)) return null;
    out.push({ key: f.key, path: f.path });
  }
  return out;
}

/** A string (cut), a finite number, a boolean or null; anything else is dropped. */
export function cleanValue(value) {
  if (value === null) return { keep: true, value: null };
  if (typeof value === "string") return { keep: true, value: value.slice(0, VALUE_MAX) };
  if (typeof value === "number") return Number.isFinite(value) ? { keep: true, value } : { keep: false };
  if (typeof value === "boolean") return { keep: true, value };
  return { keep: false };
}

/**
 * deps:
 *   actors()              every Actor document in the world
 *   users()               [{ id, name, isGM }]
 *   getProperty(doc, path)  foundry.utils.getProperty
 *   log                   { debug }: never given a name or a value
 */
export function createMembers(deps) {
  const { actors, users, getProperty, log } = deps;

  // A player character: type "character" with at least one non-GM owner.
  function owners(actor, byId) {
    const names = [];
    const ids = [];
    const own = actor.ownership ?? {};
    for (const [uid, level] of Object.entries(own)) {
      if (uid === "default" || level !== OWNER) continue;
      const u = byId.get(uid);
      if (!u || u.isGM) continue;
      if (typeof u.name === "string" && u.name) names.push(u.name.slice(0, OWNER_MAX));
      const id = userId(uid);
      if (id) ids.push(id);
    }
    return { names: names.slice(0, OWNERS_MAX), ids: ids.slice(0, OWNERS_MAX) };
  }

  // The world's users: id, name and whether a GM, and nothing else (D368).
  function worldUsers() {
    const out = [];
    for (const u of users()) {
      if (out.length >= MAX_USERS) break;
      const id = userId(u?.id);
      if (!id || typeof u.name !== "string" || !u.name.trim()) continue;
      out.push({ id, name: u.name.slice(0, USER_NAME_MAX), isGM: u.isGM === true });
    }
    return out;
  }

  function build(request) {
    const fields = checkFields(request?.fields);
    if (!fields) {
      log.debug("quest-board | actors request refused: bad fields");
      return null;
    }
    const byId = new Map(users().map((u) => [u.id, u]));
    const rows = [];
    for (const actor of actors()) {
      if (rows.length >= MAX_ACTORS) break;
      if (actor?.type !== "character") continue;
      const id = actor.id;
      if (typeof id !== "string" || !id || id.length > ID_MAX) continue;
      const { names, ids } = owners(actor, byId);
      // An actor Wayside Table made is the GM's until someone gives its player
      // Owner (the module never writes ownership): it is still the table's.
      if (names.length === 0 && !actor.flags?.["quest-board"]?.link) continue;
      const values = {};
      for (const { key, path } of fields) {
        let v;
        try { v = getProperty(actor, path); } catch { continue; }
        if (v === undefined) continue;
        const c = cleanValue(v);
        if (c.keep) values[key] = c.value;
      }
      const row = { id, name: String(actor.name ?? "").slice(0, NAME_MAX), owners: names, owner_ids: ids, values };
      if (typeof actor.img === "string" && actor.img.length > 0 && actor.img.length <= IMG_MAX) row.img = actor.img;
      rows.push(row);
    }
    // Whole frame under the transport cap: drop actors from the end, never send
    // an oversized frame.
    const known = worldUsers();
    const frame = (list) => ({ type: "event", name: "actors", data: { actors: list, users: known } });
    let list = rows;
    while (list.length > 0 && bytes(JSON.stringify(frame(list))) > FRAME_BUDGET) {
      list = list.slice(0, -1);
    }
    listed = new Set(list.map((r) => r.id));
    return frame(list);
  }

  // The actors in the last snapshot sent: the only ones the server can have
  // linked by it, so the only ones a portrait request may name (#1494).
  let listed = new Set();

  return {
    /** Whether this actor was in the last snapshot sent. */
    listed(id) {
      return listed.has(id);
    },
    /** The event frame answering a `request` frame, or null if it is refused. */
    answer(request) {
      if (request?.name !== "actors") return null;
      return build(request);
    },
  };
}
