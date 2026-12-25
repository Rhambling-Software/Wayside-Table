// A linked character, read and watched (#1249). Contract:
// docs/design/foundry-sheets.md, sections 3 and 4. No Foundry globals in here:
// the world is reached through injected functions, so the tests drive every
// path with fakes.
//
// The module reads only the paths the server sent, after checking their shape,
// only for the actors the server named, and only on the holder. It reports
// *states* (play) and *snapshots* (build); it never changes the world from
// here, and it never logs a name or a value.

export const PATH_RE = /^[A-Za-z_][A-Za-z0-9_.-]{0,99}$/;
export const TYPE_RE = /^[A-Za-z][A-Za-z0-9]{0,39}$/;
export const ID_RE = /^[A-Za-z0-9]{1,64}$/;
export const MAX_PATHS = 80;
export const MAX_ITEM_TYPES = 30;
// The server's MAX_WATCHED (services/foundry_sheets.py): a longer watch request
// is refused, so change both.
export const MAX_WATCHED = 20;
export const PLAY_QUIET_MS = 2000;
export const BUILD_QUIET_MS = 30_000;
export const PLAY_FRAME_BYTES = 16 * 1024;
export const BUILD_FRAME_BYTES = 48 * 1024;
export const STRING_MAX = 200;
export const STRING_CAP = 16000;
export const DEEP_DEPTH = 5;
export const DEEP_KEYS = 60;
export const DEEP_ITEMS = 200;

const bytes = (v) => new TextEncoder().encode(JSON.stringify(v)).length;
const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

/** One spec — `{paths, item_paths, item_types}` — if every part passes its
 *  shape check, else null. */
export function checkSpec(spec) {
  if (!isObj(spec)) return null;
  const paths = checkPaths(spec.paths);
  const itemPaths = checkPaths(spec.item_paths);
  const types = spec.item_types;
  if (!paths || !itemPaths) return null;
  if (!Array.isArray(types) || types.length > MAX_ITEM_TYPES) return null;
  if (!types.every((t) => typeof t === "string" && TYPE_RE.test(t))) return null;
  return { paths, item_paths: itemPaths, item_types: [...types] };
}

function checkPaths(list) {
  if (!Array.isArray(list) || list.length > MAX_PATHS) return null;
  const out = [];
  for (const f of list) {
    if (!isObj(f) || typeof f.path !== "string" || !PATH_RE.test(f.path)) return null;
    // `max`: a longer cut for one text path (Honey Heist's biography, #1528).
    const max = Number.isInteger(f.max) && f.max > 0 && f.max <= STRING_CAP ? f.max : undefined;
    out.push({ path: f.path, deep: f.deep === true, max });
  }
  return out;
}

/** A primitive (strings cut), or — for a `deep` path — an object or array of
 *  them, bounded in depth, keys and items. Anything else is dropped. */
export function cleanDeep(value, depth = 0) {
  if (value === null) return { keep: true, value: null };
  // dnd5e keeps some lists as Sets (an actor's statuses, its languages).
  if (value instanceof Set) value = Array.from(value);
  if (typeof value === "string") return { keep: true, value: value.slice(0, STRING_MAX) };
  if (typeof value === "boolean") return { keep: true, value };
  if (typeof value === "number") return Number.isFinite(value) ? { keep: true, value } : { keep: false };
  if (depth >= DEEP_DEPTH) return { keep: false };
  if (Array.isArray(value)) {
    const out = [];
    for (const v of value.slice(0, DEEP_ITEMS)) {
      const c = cleanDeep(v, depth + 1);
      if (c.keep) out.push(c.value);
    }
    return { keep: true, value: out };
  }
  if (isObj(value)) {
    const out = {};
    for (const [k, v] of Object.entries(value).slice(0, DEEP_KEYS)) {
      if (k === "__proto__" || k.length > 60) continue;
      const c = cleanDeep(v, depth + 1);
      if (c.keep) out[k] = c.value;
    }
    return { keep: true, value: out };
  }
  return { keep: false };
}

function setNested(target, path, value) {
  const keys = path.split(".");
  let node = target;
  keys.forEach((k, i) => {
    if (k === "__proto__") return;
    if (i === keys.length - 1) node[k] = value;
    else node = node[k] = isObj(node[k]) ? node[k] : {};
  });
}

/** The picked paths of *doc*, as a nested object of the same shape. */
export function pick(doc, fields, getProperty) {
  const out = {};
  for (const { path, deep, max } of fields) {
    let v;
    try { v = getProperty(doc, path); } catch { continue; }
    if (v === undefined) continue;
    if (!deep && (v !== null && typeof v === "object")) continue;
    const c = typeof v === "string" && max ? { keep: true, value: v.slice(0, max) } : cleanDeep(v);
    if (c.keep) setNested(out, path, c.value);
  }
  return out;
}

/** An actor as the server's spec reads it: its picked paths, and its items of
 *  the listed types with theirs. */
export function readActor(actor, spec, getProperty) {
  const out = pick(actor, spec.paths, getProperty);
  const items = [];
  const list = actor.items?.contents ?? Array.from(actor.items ?? []);
  for (const item of list) {
    if (!spec.item_types.includes(item?.type)) continue;
    items.push(pick(item, spec.item_paths, getProperty));
  }
  out.items = items;
  return out;
}

// Which changes to an actor matter. A diff check on the *keys* of the change,
// not a read of any value.
const PLAY_KEYS = ["attributes", "resources", "spells"];
// "currency": a dnd5e character's coins (#1464) travel in the build report,
// for the party ledger; they are never part of the build itself.
const BUILD_KEYS = ["details", "build", "skills", "abilities", "traits", "saves", "perception", "proficiencies", "tools", "currency", "biography", "stats", "descriptor", "bear-type", "role", "hat", "hat2a", "hat2b", "disguise"];

/** What an `updateActor` change touches: { play, build }. */
export function classifyChange(change) {
  const out = { play: false, build: false };
  if (!isObj(change)) return out;
  if ("name" in change) out.build = true;
  const sys = isObj(change.system) ? change.system : {};
  const flat = isObj(change.system) ? Object.keys(sys) : [];
  // A dotted key ("system.attributes.hp.value") arrives as a nested object in
  // `change`, but a flattened diff may use the dotted form: look at both.
  for (const k of [...flat, ...Object.keys(change).filter((x) => x.startsWith("system."))]) {
    const head = k.startsWith("system.") ? k.split(".")[1] : k;
    if (PLAY_KEYS.includes(head)) out.play = true;
    if (BUILD_KEYS.includes(head)) out.build = true;
  }
  return out;
}

/**
 * deps:
 *   actors()              every Actor document in the world
 *   getActor(id)          one actor, or null
 *   getProperty(doc, p)   foundry.utils.getProperty
 *   send(frame)           send a frame to Wayside Table
 *   isHolder()            true while this browser holds the link
 *   setTimeout, clearTimeout
 *   log                   { debug }: never given a name or a value
 */
export function createCharacters(deps) {
  const { getActor, getProperty, send, isHolder, setTimeout, clearTimeout, log } = deps;
  let watched = new Set();
  let playSpec = null;
  let buildSpec = null;
  const playTimers = new Map();
  const buildTimers = new Map();
  const playDirty = new Set();

  function clearAll() {
    for (const t of playTimers.values()) clearTimeout(t);
    for (const t of buildTimers.values()) clearTimeout(t);
    playTimers.clear();
    buildTimers.clear();
    playDirty.clear();
  }

  /** The play frames for *ids*: as many as it takes, each under the cap. An
   *  actor too large by itself goes without its spells, so its hit points still
   *  arrive; one that is too large even then is left out. */
  function playFrames(ids) {
    if (!playSpec) return [];
    const rows = [];
    for (const id of ids) {
      const actor = getActor(id);
      if (!actor) continue;
      rows.push({ id, actor: readActor(actor, playSpec, getProperty) });
    }
    const frame = (list) => ({ type: "event", name: "character_play", data: { actors: list } });
    const fits = (list) => bytes(frame(list)) <= PLAY_FRAME_BYTES;
    const out = [];
    let list = [];
    for (let row of rows.slice(0, MAX_WATCHED)) {
      if (!fits([row])) {
        row = { ...row, actor: { ...row.actor, items: row.actor.items.filter((i) => i.type !== "spell") } };
        if (!fits([row])) continue;
      }
      if (list.length && !fits([...list, row])) {
        out.push(frame(list));
        list = [];
      }
      list.push(row);
    }
    if (list.length) out.push(frame(list));
    return out;
  }

  function buildFrame(id) {
    if (!buildSpec) return null;
    const actor = getActor(id);
    if (!actor) return null;
    const frame = { type: "event", name: "character_build", data: { id, actor: readActor(actor, buildSpec, getProperty) } };
    if (bytes(frame) > BUILD_FRAME_BYTES) {
      log.debug("quest-board | a character's build is too large to report");
      return null;
    }
    return frame;
  }

  function flushPlay(id) {
    playTimers.delete(id);
    if (!isHolder() || !watched.has(id)) return;
    const due = [id, ...[...playDirty].filter((x) => x !== id)];
    playDirty.clear();
    for (const t of due) {
      if (t !== id) {
        clearTimeout(playTimers.get(t));
        playTimers.delete(t);
      }
    }
    for (const frame of playFrames(due)) send(frame);
  }

  function markPlay(id) {
    if (playTimers.has(id)) {
      // Trailing debounce: another change inside the window waits for it.
      clearTimeout(playTimers.get(id));
    }
    playDirty.add(id);
    playTimers.set(id, setTimeout(() => flushPlay(id), PLAY_QUIET_MS));
  }

  function markBuild(id) {
    clearTimeout(buildTimers.get(id));
    buildTimers.set(id, setTimeout(() => {
      buildTimers.delete(id);
      if (!isHolder() || !watched.has(id)) return;
      const frame = buildFrame(id);
      if (frame) send(frame);
    }, BUILD_QUIET_MS));
  }

  return {
    /** The server's `watch` request: true when it was one (handled or refused). */
    watch(frame) {
      if (frame?.name !== "watch") return false;
      if (!isHolder()) return true;
      const play = checkSpec(frame.play);
      const build = checkSpec(frame.build);
      const actors = Array.isArray(frame.actors) ? frame.actors : null;
      if (!play || !build || !actors || actors.length > MAX_WATCHED || !actors.every((a) => isObj(a) && ID_RE.test(String(a.id)))) {
        log.debug("quest-board | watch refused: bad request");
        return true;
      }
      clearAll();
      playSpec = play;
      buildSpec = build;
      watched = new Set(actors.map((a) => a.id));
      // A full snapshot of every watched actor, hooks or not: it covers the
      // time between sessions and a world nobody had open.
      // An actor deleted while nobody was connected is said to be gone now:
      // its delete hook had no one to tell (#1776).
      for (const id of [...watched]) {
        if (getActor(id)) continue;
        watched.delete(id);
        send({ type: "event", name: "character_gone", data: { id } });
      }
      for (const f of playFrames([...watched])) send(f);
      for (const id of watched) {
        const b = buildFrame(id);
        if (b) send(b);
      }
      return true;
    },
    /** `updateActor`. */
    onUpdateActor(actor, change) {
      const id = actor?.id;
      if (!isHolder() || !watched.has(id)) return;
      const c = classifyChange(change);
      if (c.play) markPlay(id);
      if (c.build) markBuild(id);
    },
    /** `createItem`, `updateItem`, `deleteItem`: an embedded change. A potion
     *  is play and build both: one more or one fewer is a change of build, so
     *  *whole* (an item that came or went) reports both (#1770); a count that
     *  moved is play alone. A spell is read with the play state only for its
     *  name, so any change to one is build as well (#1771). */
    onItem(item, whole = false) {
      const parent = item?.parent;
      const id = parent?.id;
      if (!isHolder() || !watched.has(id) || !playSpec || !buildSpec) return;
      const type = item.type;
      const played = playSpec.item_types.includes(type);
      if (played) markPlay(id);
      if ((whole || !played || type === "spell") && buildSpec.item_types.includes(type)) markBuild(id);
    },
    /** `createActiveEffect`, `updateActiveEffect`, `deleteActiveEffect`: a
     *  dnd5e condition is an effect on the actor (#1399), play state. */
    onEffect(effect) {
      const parent = effect?.parent;
      const id = parent?.id;
      if (!isHolder() || !watched.has(id) || !playSpec) return;
      markPlay(id);
    },
    /** `deleteActor`. */
    onDeleteActor(actor) {
      const id = actor?.id;
      if (!watched.has(id)) return;
      watched.delete(id);
      clearTimeout(playTimers.get(id));
      clearTimeout(buildTimers.get(id));
      if (isHolder()) send({ type: "event", name: "character_gone", data: { id } });
    },
    /** Whether the server asked for this actor to be watched (#1494). */
    isWatched(id) {
      return watched.has(id);
    },
    /** This browser stopped being the holder, or the link ended. */
    reset() {
      clearAll();
      watched = new Set();
      playSpec = buildSpec = null;
    },
    /** The build report for a command's result. */
    readBuild(actor, spec) {
      const s = checkSpec(spec);
      return s ? { actor: readActor(actor, s, getProperty) } : null;
    },
  };
}
