// The world's maps, sent to Wayside Table (#689, D383). Contract:
// docs/design/foundry-push.md, "Scenes". No Foundry globals in here: the world
// is reached through injected functions, so the tests drive every path.
//
// Only a Scene's id and name leave the world. They go on connect and when a
// Scene is made, renamed or deleted, and only from the holder's browser. Nothing
// here ever activates, views or moves a Scene: Wayside Table only reads the list.

export const MAX_SCENES = 500;
export const ID_MAX = 64;
export const NAME_MAX = 200;
export const MAX_FRAME_BYTES = 64 * 1024;
const FRAME_BUDGET = MAX_FRAME_BYTES - 1024;
export const DEBOUNCE_MS = 500;
const ID_RE = /^[A-Za-z0-9]{1,64}$/;

const bytes = (text) => new TextEncoder().encode(text).length;

/** Whether an updateScene change renamed the Scene. */
export function renamed(change) {
  return Boolean(change) && Object.prototype.hasOwnProperty.call(change, "name");
}

/**
 * deps:
 *   scenes()      every Scene document in the world
 *   send(frame)   the link's send
 *   isHolder()    whether this browser holds the link
 *   setTimeout / clearTimeout
 *   log           { debug }: never given a name
 */
export function createScenes(deps) {
  const { scenes, send, isHolder, setTimeout, clearTimeout, log } = deps;
  let timer = null;

  /** The `scenes` event frame: [{ id, name }], under the transport cap. */
  function frame() {
    const rows = [];
    for (const s of scenes()) {
      if (rows.length >= MAX_SCENES) break;
      const id = s?.id;
      if (typeof id !== "string" || !ID_RE.test(id)) continue;
      rows.push({ id, name: String(s.name ?? "").slice(0, NAME_MAX) });
    }
    const make = (list) => ({ type: "event", name: "scenes", data: { scenes: list } });
    let list = rows;
    while (list.length > 0 && bytes(JSON.stringify(make(list))) > FRAME_BUDGET) list = list.slice(0, -1);
    return make(list);
  }

  function report() {
    if (!isHolder()) return false;
    send(frame());
    log.debug("quest-board | scenes reported");
    return true;
  }

  return {
    frame,
    /** Send the list now (the holder just connected). */
    report,
    /** A Scene was made, renamed or deleted: send the list, once for a burst. */
    changed() {
      if (timer !== null) clearTimeout(timer);
      timer = setTimeout(() => {
        timer = null;
        report();
      }, DEBOUNCE_MS);
    },
    /** The link is gone or this browser is not the holder: drop a pending send. */
    reset() {
      if (timer !== null) clearTimeout(timer);
      timer = null;
    },
  };
}
