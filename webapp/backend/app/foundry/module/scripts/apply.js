// Applying command frames. No Foundry globals in here: the world is reached
// through injected functions, so the tests drive every path with fakes.
// Contract: docs/design/foundry-push.md, "Commands" and "Applied once".
//
// Nothing here logs a payload, a label or an error text: only a command's id
// and kind.

export const KINDS = Object.freeze(["create_actor", "update_actor"]);
export const FLAG_SCOPE = "quest-board";
export const ERROR_MAX = 500;
const PACK_RE = /^[a-z0-9_-]+\.[a-z0-9_-]+$/i;
const ID_RE = /^[A-Za-z0-9]{1,64}$/;

class Refused extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const qbFlags = (actor) => actor?.flags?.[FLAG_SCOPE] ?? null;

/** https: URLs and Foundry-relative systems/ and modules/ paths only. */
export function imgAllowed(img) {
  if (typeof img !== "string") return false;
  if (/^https:\/\//i.test(img)) return true;
  return /^(systems|modules)\/[^:]*$/.test(img) && !img.includes("..");
}

const JOURNAL_HTML_MAX = 200 * 1024;
const FOLDER_NAME = "Quest Board";
const PAGE_NAME = "Quest Board";

const isNum = (v) => typeof v === "number" && Number.isFinite(v);

/**
 * pf2e checks `system.attributes.hp.value` against the actor's OLD max inside
 * one update, so {value: 45, max: 45} sent to a 40/40 actor ends at 40/45.
 * The rule (owner-accepted): an actor at full HP before stays full at the new
 * max; a damaged one keeps its current value, clamped to the new max.
 *
 * `system` is the patch's system data, `current` the target's present
 * `system.attributes.hp`. Returns { system, hpValue }: the system data to write
 * first (hp.value removed, max kept) and the value to write in a second update,
 * or null when none is needed. No hp in the patch, or an unreadable current hp,
 * leaves the patch untouched. The input is not modified.
 */
export function planHpUpdate(system, current) {
  const hp = system?.attributes?.hp;
  if (!isObj(hp) || !("value" in hp)) return { system, hpValue: null };
  const oldValue = current?.value;
  const oldMax = current?.max;
  if (!isNum(oldValue) || !isNum(oldMax)) return { system, hpValue: null };
  const newMax = isNum(hp.max) ? hp.max : oldMax;
  const newValue = oldValue >= oldMax ? newMax : Math.min(oldValue, newMax);
  const { value: _drop, ...hpRest } = hp; // eslint-disable-line no-unused-vars
  const attributes = { ...system.attributes };
  if (Object.keys(hpRest).length) attributes.hp = hpRest;
  else delete attributes.hp;
  return {
    system: { ...system, attributes },
    hpValue: newValue === oldValue ? null : newValue,
  };
}

/** The optional journal of a payload's document, checked. Throws Refused. */
function checkJournal(j) {
  if (j === undefined || j === null) return;
  if (!isObj(j)) throw new Refused("invalid", "The journal is malformed.");
  if (typeof j.title !== "string" || j.title.length < 1 || j.title.length > 200) throw new Refused("invalid", "The journal's title is malformed.");
  if (typeof j.html !== "string" || new TextEncoder().encode(j.html).length > JOURNAL_HTML_MAX) throw new Refused("invalid", "The journal's text is malformed or too large.");
}

/** The document of a payload, checked. Returns its link. Throws Refused. */
function checkDocument(doc) {
  if (!isObj(doc)) throw new Refused("invalid", "The command has no document.");
  if (typeof doc.name !== "string" || !doc.name.trim()) throw new Refused("invalid", "The document has no name.");
  if (doc.type !== undefined && doc.type !== "npc" && doc.type !== "@npc") throw new Refused("not_allowed", "Only npc actors are allowed.");
  if (doc.type === "@npc" && doc.system !== undefined) throw new Refused("invalid", "A generic npc carries no system data.");
  if (doc.system !== undefined && !isObj(doc.system)) throw new Refused("invalid", "The document's system data is malformed.");
  if (doc.img !== undefined && doc.img !== null && !imgAllowed(doc.img)) throw new Refused("invalid", "The document's image is not allowed.");
  checkJournal(doc.journal);
  const link = doc.flags?.[FLAG_SCOPE]?.link;
  if (typeof link !== "string" || !link) throw new Refused("invalid", "The document has no link.");
  return link;
}

/**
 * deps:
 *   actors()                  iterable of the world's actors (game.actors)
 *   getActor(id)              the actor with that Foundry id, or null
 *   createActor(data)         creates, returns the actor ({ id, uuid })
 *   updateActor(actor, data)  updates, returns the actor
 *   fromCompendium(pack, id)  plain data of a pack entry, or null if absent
 *   log                       { debug }
 * Generic-fallback deps (all optional; a command that needs one that is
 * missing is refused):
 *   actorTypes()              the world's Actor types (game.documentTypes.Actor)
 *   journals()                iterable of the world's journals (game.journal)
 *   fromUuid(uuid)            the document with that uuid, or null
 *   createJournal(data)       creates a JournalEntry, returns it ({ id, uuid })
 *   updateJournal(j, patch)   updates a JournalEntry, returns it
 *   updateJournalPage(j, patch)  updates the first text page of the journal
 *   journalFolder()           the id of the "Quest Board" JournalEntry folder,
 *                             made on first use
 *   cleanHtml(html)           Foundry's own HTML cleaning, when the core has it
 */
export function createApplier(deps) {
  const { actors, getActor, createActor, updateActor, fromCompendium, log } = deps;
  const { actorTypes, journals, fromUuid, createJournal, updateJournal, journalFolder, cleanHtml } = deps;
  const inFlight = new Set();

  function findByCommand(commandId) {
    for (const a of actors()) if (qbFlags(a)?.command === commandId) return a;
    return null;
  }
  function findByLink(link) {
    for (const a of actors()) if (qbFlags(a)?.link === link) return a;
    return null;
  }

  /** "@npc" becomes the world's NPC type; anything else is already "npc". */
  function resolveType(doc) {
    if (doc.type !== "@npc") return "npc";
    const types = typeof actorTypes === "function" ? Array.from(actorTypes() ?? []) : [];
    if (types.includes("npc")) return "npc";
    const other = types.find((t) => typeof t === "string" && t !== "base");
    if (!other) throw new Refused("not_allowed", "This world has no actor type for an NPC.");
    return other;
  }

  function needJournalDeps() {
    if (!createJournal || !journals || !journalFolder) throw new Refused("not_allowed", "This module cannot make journals.");
  }
  function findJournalByCommand(commandId) {
    for (const j of journals()) if (qbFlags(j)?.command === commandId) return j;
    return null;
  }
  const clean = (html) => (typeof cleanHtml === "function" ? cleanHtml(html) : html);

  async function makeJournal(id, link, journal) {
    needJournalDeps();
    const folder = await journalFolder();
    return createJournal({
      name: journal.title,
      ownership: { default: 0 }, // GMs only
      ...(folder ? { folder } : {}),
      pages: [{ name: PAGE_NAME, type: "text", text: { format: 1, content: clean(journal.html) } }],
      flags: { [FLAG_SCOPE]: { link, command: id } },
    });
  }

  const ref = (actor, extra) => ({ document_id: actor.id, uuid: actor.uuid ?? `Actor.${actor.id}`, ...extra });
  const done = (actor) => ref(actor, { duplicate: true, created: false, from_compendium: false });

  async function create(id, payload, doc, link) {
    // An explicit allowlist, as for an update: only these keys reach
    // Actor.create, and only our own flag scope. Nothing the server sends can
    // set ownership, folders, embedded documents or another module's flags.
    const ours = { [FLAG_SCOPE]: { link, command: id } };
    const type = resolveType(doc);
    let journalDoc = null;
    if (isObj(doc.journal)) {
      // Found by its command flag first, so a retry after a half-done create
      // neither duplicates the journal nor the actor.
      needJournalDeps();
      journalDoc = findJournalByCommand(id) ?? (await makeJournal(id, link, doc.journal));
      ours[FLAG_SCOPE].journal = journalDoc.uuid ?? `JournalEntry.${journalDoc.id}`;
    }
    let data = { name: doc.name, type, flags: ours };
    if (doc.img) data.img = doc.img;
    if (isObj(doc.system)) data.system = doc.system;
    let fromPack = false;
    const comp = payload.compendium;
    if (comp !== null && comp !== undefined) {
      if (!isObj(comp) || !PACK_RE.test(String(comp.pack)) || !ID_RE.test(String(comp.id))) {
        throw new Refused("invalid", "The compendium reference is malformed.");
      }
      let base = null;
      try { base = await fromCompendium(comp.pack, comp.id); } catch { base = null; }
      if (isObj(base)) {
        // The world's own compendium entry is trusted (it is the world's own
        // data, not ours); copy it whole except for its identity, placement,
        // ownership and bookkeeping, and add only our flag scope.
        const { _id, folder, ownership, _stats, sort, ...rest } = base; // eslint-disable-line no-unused-vars
        data = { ...rest, name: doc.name, type: rest.type ?? "npc", flags: { ...(rest.flags ?? {}), ...ours } };
        if (doc.img) data.img = doc.img;
        fromPack = true;
      } // else: pack or entry absent in this world, use the document
    }
    const actor = await createActor(data);
    return ref(actor, { duplicate: false, created: true, from_compendium: fromPack });
  }

  /** Rewrites the journal an actor links to, or makes it again when gone. A
   *  journal without our link flag is never touched (and not replaced). */
  async function syncJournal(id, target, link, journal) {
    needJournalDeps();
    const uuid = qbFlags(target)?.journal;
    let existing = null;
    if (typeof uuid === "string" && uuid && typeof fromUuid === "function") {
      try { existing = await fromUuid(uuid); } catch { existing = null; }
    }
    if (existing) {
      if (!qbFlags(existing)?.link) return; // not ours: leave it alone
      await updateJournal(existing, { name: journal.title });
      const page = existing.pages?.contents?.[0] ?? Array.from(existing.pages ?? [])[0];
      if (page && typeof page.update === "function") {
        await page.update({ "text.content": clean(journal.html) });
      } else if (typeof deps.updateJournalPage === "function") {
        await deps.updateJournalPage(existing, { "text.content": clean(journal.html) });
      }
      return;
    }
    const made = findJournalByCommand(id) ?? (await makeJournal(id, link, journal));
    await updateActor(target, { [`flags.${FLAG_SCOPE}.journal`]: made.uuid ?? `JournalEntry.${made.id}` });
  }

  async function run(id, kind, payload) {
    if (!isObj(payload)) throw new Refused("invalid", "The command has no payload.");
    if (payload.document_type !== undefined && payload.document_type !== "Actor") {
      throw new Refused("not_allowed", "Only Actor documents are allowed.");
    }
    const doc = payload.document;
    const link = checkDocument(doc);

    // Applied once: the command flag is world data, so this survives a reload
    // and a handoff to another GM's browser.
    const prior = findByCommand(id);
    if (kind === "create_actor") {
      if (prior) return done(prior);
      const linked = findByLink(link);
      if (linked) return done(linked);
      return create(id, payload, doc, link);
    }

    // update_actor: only name, img and system are ever written.
    if (typeof payload.document_id !== "string" || !payload.document_id) {
      throw new Refused("invalid", "The update has no document id.");
    }
    if (prior) return done(prior); // this very command already ran (created the replacement)
    let target = getActor(payload.document_id);
    if (target && !qbFlags(target)) {
      throw new Refused("not_allowed", "That actor was not made by Quest Board.");
    }
    target = target ?? findByLink(link);
    if (!target) return create(id, payload, doc, link); // created: true; the server moves the link
    const patch = { name: doc.name };
    if (doc.img) patch.img = doc.img;
    if (isObj(doc.journal)) await syncJournal(id, target, link, doc.journal);
    let hpValue = null;
    if (doc.system !== undefined) {
      const plan = planHpUpdate(doc.system, target.system?.attributes?.hp);
      patch.system = plan.system;
      hpValue = plan.hpValue;
    }
    let updated = await updateActor(target, patch);
    // Second step, after the new max is in place (see planHpUpdate).
    if (hpValue !== null) {
      updated = (await updateActor(updated ?? target, { "system.attributes.hp.value": hpValue })) ?? updated;
    }
    return ref(updated ?? target, { duplicate: false, created: false, from_compendium: false });
  }

  /**
   * Apply one command frame. Resolves to { frame, kind, ok, ... } where frame
   * is the `result` frame to send; never throws. Null for a frame with no id
   * or one already running.
   */
  async function apply(frame) {
    const id = frame?.id;
    const kind = frame?.kind;
    if (typeof id !== "string" || !id) return null;
    if (inFlight.has(id)) return null;
    inFlight.add(id);
    log.debug(`quest-board | command ${id} ${typeof kind === "string" ? kind : "?"}`);
    try {
      if (!KINDS.includes(kind)) throw new Refused("not_allowed", "That kind of command is not allowed.");
      const result = await run(id, kind, frame.payload);
      return { frame: { type: "result", id, ok: true, result }, kind, ok: true, result };
    } catch (err) {
      const code = err instanceof Refused ? err.code : "foundry_error";
      const text = String(err instanceof Refused ? err.message : (err?.message ?? "Foundry could not apply this.")).slice(0, ERROR_MAX);
      log.debug(`quest-board | command ${id} refused: ${code}`);
      return { frame: { type: "result", id, ok: false, error_code: code, error: text }, kind, ok: false, error: text };
    } finally {
      inFlight.delete(id);
    }
  }

  return { apply };
}

/** The `scene_activated` event frame for an updateScene change, or null. */
export function sceneEvent(scene, change) {
  if (!scene || !change || change.active !== true) return null;
  return { type: "event", name: "scene_activated", data: { id: scene.id, name: String(scene.name ?? "").slice(0, 200) } };
}
