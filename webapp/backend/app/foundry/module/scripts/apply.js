// Applying command frames. No Foundry globals in here: the world is reached
// through injected functions, so the tests drive every path with fakes.
// Contract: docs/design/foundry-push.md, "Commands" and "Applied once".
//
// Nothing here logs a payload, a label or an error text: only a command's id
// and kind.

export const CHARACTER_KINDS = Object.freeze(["create_character", "update_character", "set_play"]);
export const VIEW_KIND = "view_scene";
export const SHOW_KIND = "show_journal";
export const KINDS = Object.freeze(["create_actor", "update_actor", "create_journal", "update_journal", ...CHARACTER_KINDS, VIEW_KIND, SHOW_KIND]);
const JOURNAL_KINDS = Object.freeze(["create_journal", "update_journal"]);
export const TABLE_PAGE = "For the table";
export const GM_PAGE = "GM notes";
export const FLAG_SCOPE = "quest-board";
export const ERROR_MAX = 500;
const PACK_RE = /^[a-z0-9_-]+\.[a-z0-9_-]+$/i;
const ID_RE = /^[A-Za-z0-9]{1,64}$/;

export class Refused extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

/** Thrown by a run whose browser no longer holds the link (#1766). */
export class Stopped extends Error {}

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const qbFlags = (actor) => actor?.flags?.[FLAG_SCOPE] ?? null;

const OWN_IMG_PATH = "/api/foundry/img/";
const OWN_IMG_REST = /^[A-Za-z0-9_-]{1,128}\.(webp|png|jpe?g|gif|avif)$/;

/**
 * https: URLs and Foundry-relative systems/ and modules/ paths, and the
 * picture links of this module's own Wayside Table: `origin` (no trailing slash)
 * plus `/api/foundry/img/` and `{token}.{ext}` (Foundry wants an extension), which a plain-http install needs
 * (#150). Nothing else under the origin is allowed.
 */
export function imgAllowed(img, origin) {
  if (typeof img !== "string") return false;
  if (/^https:\/\//i.test(img)) return true;
  if (typeof origin === "string" && origin) {
    const prefix = origin.replace(/\/+$/, "") + OWN_IMG_PATH;
    if (img.startsWith(prefix) && OWN_IMG_REST.test(img.slice(prefix.length))) return true;
  }
  return /^(systems|modules)\/[^:]*$/.test(img) && !img.includes("..");
}

const JOURNAL_HTML_MAX = 200 * 1024;
const FOLDER_NAME = "Wayside Table";
const PAGE_NAME = "Wayside Table";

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

/** The optional token of an actor document: only `texture.src`, and only an
 *  allowed picture. Throws Refused. */
function checkToken(token, origin) {
  if (token === undefined || token === null) return;
  const texture = isObj(token) ? token.texture : null;
  if (!isObj(token) || Object.keys(token).some((k) => k !== "texture") || !isObj(texture) || Object.keys(texture).some((k) => k !== "src")) {
    throw new Refused("invalid", "The document's token is malformed.");
  }
  if (!imgAllowed(texture.src, origin)) throw new Refused("invalid", "The document's token image isn't allowed.");
}

/** The document of a payload, checked. Returns its link. Throws Refused. */
function checkDocument(doc, origin) {
  if (!isObj(doc)) throw new Refused("invalid", "The command has no document.");
  if (typeof doc.name !== "string" || !doc.name.trim()) throw new Refused("invalid", "The document has no name.");
  if (doc.type !== undefined && doc.type !== "npc" && doc.type !== "@npc" && doc.type !== "character") throw new Refused("not_allowed", "Only NPC actors are allowed.");
  if (doc.type === "@npc" && doc.system !== undefined) throw new Refused("invalid", "A generic npc carries no system data.");
  if (doc.system !== undefined && !isObj(doc.system)) throw new Refused("invalid", "The document's system data is malformed.");
  if (doc.img !== undefined && doc.img !== null && !imgAllowed(doc.img, origin)) throw new Refused("invalid", "The document's image isn't allowed.");
  checkJournal(doc.journal);
  checkToken(doc.prototypeToken, origin);
  const link = doc.flags?.[FLAG_SCOPE]?.link;
  if (typeof link !== "string" || !link) throw new Refused("invalid", "The document has no link.");
  return link;
}

const PAGE_NAMES = [TABLE_PAGE, GM_PAGE];
const OWNERSHIP_LEVELS = [0, 2];

/** A level the server may give: 0 (GMs only) or 2 (observer), as `{default}`
 *  and nothing else. 3 (owner) and every other value is refused. */
function checkOwnership(o) {
  if (!isObj(o) || Object.keys(o).some((k) => k !== "default") || !OWNERSHIP_LEVELS.includes(o.default)) {
    throw new Refused("invalid", "The journal's ownership isn't allowed.");
  }
  return o.default;
}

/** A wiki page's journal document, checked. Returns its link. Throws Refused. */
function checkJournalDocument(doc) {
  if (!isObj(doc)) throw new Refused("invalid", "The command has no document.");
  if (typeof doc.name !== "string" || doc.name.length < 1 || doc.name.length > 200) throw new Refused("invalid", "The journal has no usable name.");
  checkOwnership(doc.ownership);
  if (!Array.isArray(doc.pages) || doc.pages.length < 1 || doc.pages.length > PAGE_NAMES.length) throw new Refused("invalid", "The journal's pages are malformed.");
  const seen = new Set();
  for (const page of doc.pages) {
    if (!isObj(page) || !PAGE_NAMES.includes(page.name) || seen.has(page.name)) throw new Refused("invalid", "The journal's pages are malformed.");
    seen.add(page.name);
    if (typeof page.html !== "string" || new TextEncoder().encode(page.html).length > JOURNAL_HTML_MAX) throw new Refused("invalid", "A journal page is malformed or too large.");
    checkOwnership(page.ownership);
  }
  if (doc.pages[0].name !== TABLE_PAGE) throw new Refused("invalid", "The journal's pages are malformed.");
  const link = doc.flags?.[FLAG_SCOPE]?.link;
  if (typeof link !== "string" || !link) throw new Refused("invalid", "The document has no link.");
  return link;
}

const SHOW_USERS_MAX = 50;

/** A handout's journal document (D389, D390), checked: a name, one block of
 *  HTML, an ownership of `default` 0 or 2 and `users` observers only (never
 *  owners), and our link. Returns { link, default, users }. Throws Refused. */
export function checkShowDocument(doc) {
  if (!isObj(doc)) throw new Refused("invalid", "The command has no document.");
  if (typeof doc.name !== "string" || doc.name.length < 1 || doc.name.length > 200) throw new Refused("invalid", "The journal has no usable name.");
  if (typeof doc.html !== "string" || new TextEncoder().encode(doc.html).length > JOURNAL_HTML_MAX) throw new Refused("invalid", "The journal's text is malformed or too large.");
  const o = doc.ownership;
  if (!isObj(o) || Object.keys(o).some((k) => k !== "default" && k !== "users") || !OWNERSHIP_LEVELS.includes(o.default)) {
    throw new Refused("invalid", "The journal's ownership is not allowed.");
  }
  const users = o.users ?? {};
  if (!isObj(users) || Object.keys(users).length > SHOW_USERS_MAX || Object.entries(users).some(([k, v]) => !ID_RE.test(k) || v !== 2)) {
    throw new Refused("invalid", "The journal's ownership is not allowed.");
  }
  const link = doc.flags?.[FLAG_SCOPE]?.link;
  if (typeof link !== "string" || !link) throw new Refused("invalid", "The document has no link.");
  return { link, default: o.default, users };
}

/** The whole ownership to write so exactly `wanted` holds, for an update with
 *  `{ recursive: false }`, which replaces the field rather than merging it.
 *  Observers no longer named are left out; anyone above or below observer (the
 *  GM who owns the journal, a level someone set in Foundry) is kept as it is.
 *  Core 14 refuses the `-=id` deletion key inside ownership, which is why this
 *  writes the whole field (v5.3.0-rc1 live check). */
export function ownershipPatch(existing, wanted) {
  const out = {};
  for (const [k, v] of Object.entries(isObj(existing) ? existing : {})) {
    if (k !== "default" && v !== 2) out[k] = v;
  }
  return { ...out, default: wanted.default, ...wanted.users };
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
 *   updateJournal(j, patch, options)  updates a JournalEntry, returns it;
 *                             options go to Foundry's update as they are
 *   updateJournalPage(j, patch)  updates the first text page of the journal
 *   journalFolder()           the id of the "Wayside Table" JournalEntry folder,
 *                             made on first use
 *   cleanHtml(html)           Foundry's own HTML cleaning, when the core has it
 * Send to the live scene (D384, #152), optional; without them a command that
 * asks for a token only creates or updates the actor and reports `placed: false`:
 *   viewedScene()             the Scene this GM is looking at (canvas.scene), or null
 *   placeToken(scene, actor, data)  makes a Token of the actor's prototype on the
 *                             scene, `data` = { x, y, hidden, flags }; returns it
 * Wiki-page journals (#13) also use journals(), journalFolder(), createJournal,
 * updateJournal and cleanHtml, and:
 *   createPage(journal, data)  adds a text page to a journal
 *   deletePage(page)           removes one
 *   origin                     this module's Wayside Table origin, for picture links
 * Handouts and "Previously on..." (D389, D390):
 *   showJournal(journal, users)  shows it to the players who may observe it, or
 *                              only to `users` (Journal.show; never `force`)
 */
export function createApplier(deps) {
  const { actors, getActor, createActor, updateActor, fromCompendium, log } = deps;
  const { actorTypes, journals, fromUuid, createJournal, updateJournal, journalFolder, cleanHtml, origin } = deps;
  const inFlight = new Set();
  // A command sent again while its first run was still going, by id.
  const resent = new Map();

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
    const types = typeof actorTypes === "function" ? Array.from(actorTypes() ?? []) : [];
    if (doc.type === "character") {
      // A system with no NPC type (Honey Heist, #1528) takes its NPCs as
      // characters; one that has an npc type is never given a character here.
      if (types.includes("npc") || !types.includes("character")) throw new Refused("not_allowed", "Only NPC actors are allowed.");
      return "character";
    }
    if (doc.type !== "@npc") return "npc";
    if (types.includes("npc")) return "npc";
    const other = types.find((t) => typeof t === "string" && t !== "base");
    if (!other) throw new Refused("not_allowed", "This world has no actor type for an NPC.");
    return other;
  }

  function needJournalDeps() {
    if (!createJournal || !journals || !journalFolder) throw new Refused("not_allowed", "This module can't make journals.");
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

  function findJournalByLink(link) {
    for (const j of journals()) if (qbFlags(j)?.link === link) return j;
    return null;
  }
  /** A wiki page's journal, by its link: one with a page of ours in it. The GM's
   *  own journal beside an actor carries the actor's link and none of our page
   *  flags, and must never be opened to players. */
  function findWikiJournalByLink(link) {
    for (const j of journals()) if (qbFlags(j)?.link === link && pagesOf(j).some((p) => qbFlags(p)?.page === true)) return j;
    return null;
  }
  const pagesOf = (journal) => Array.from(journal?.pages?.contents ?? journal?.pages ?? []);
  /** A page Wayside Table made, by its name: a page of the GM's own is not ours. */
  const ourPage = (journal, name) => pagesOf(journal).find((p) => p?.name === name && qbFlags(p)?.page === true) ?? null;
  const pageData = (page) => ({
    name: page.name,
    type: "text",
    text: { format: 1, content: clean(page.html) },
    ownership: { default: page.ownership.default },
    flags: { [FLAG_SCOPE]: { page: true } },
  });
  const journalRef = (j, extra) => ({ document_id: j.id, uuid: j.uuid ?? `JournalEntry.${j.id}`, ...extra });

  async function createWikiJournal(id, link, doc) {
    needJournalDeps();
    const folder = await journalFolder();
    const made = await createJournal({
      name: doc.name,
      ownership: { default: doc.ownership.default },
      ...(folder ? { folder } : {}),
      pages: doc.pages.map(pageData),
      flags: { [FLAG_SCOPE]: { link, command: id } },
    });
    return journalRef(made, { duplicate: false, created: true, from_compendium: false });
  }

  async function runJournal(id, kind, payload) {
    if (payload.document_type !== "JournalEntry") throw new Refused("not_allowed", "Only JournalEntry documents are allowed.");
    const doc = payload.document;
    const link = checkJournalDocument(doc);
    needJournalDeps();
    // Applied once, by the command flag, which is world data.
    const prior = findJournalByCommand(id);
    if (prior) return journalRef(prior, { duplicate: true, created: false, from_compendium: false });
    if (kind === "create_journal") {
      const linked = findWikiJournalByLink(link);
      if (linked) return journalRef(linked, { duplicate: true, created: false, from_compendium: false });
      return createWikiJournal(id, link, doc);
    }
    if (typeof payload.document_id !== "string" || !payload.document_id) {
      throw new Refused("invalid", "The update has no document id.");
    }
    let target = null;
    for (const j of journals()) if (j?.id === payload.document_id) { target = j; break; }
    // A journal that is not ours is never touched (and not replaced).
    if (target && !qbFlags(target)?.link) throw new Refused("not_allowed", "Wayside Table didn't make that journal.");
    target = target ?? findWikiJournalByLink(link);
    if (!target) return createWikiJournal(id, link, doc);
    await updateJournal(target, { name: doc.name, ownership: { default: doc.ownership.default } });
    for (const page of doc.pages) {
      const found = ourPage(target, page.name);
      if (found) {
        await found.update({ "text.content": clean(page.html), ownership: { default: page.ownership.default } });
      } else {
        if (typeof deps.createPage !== "function") throw new Refused("not_allowed", "This module can't add journal pages.");
        await deps.createPage(target, pageData(page));
      }
    }
    // The GM page is removed when the page no longer has GM notes.
    if (!doc.pages.some((p) => p.name === GM_PAGE)) {
      const gm = ourPage(target, GM_PAGE);
      if (gm) {
        if (typeof deps.deletePage !== "function") throw new Refused("not_allowed", "This module can't remove journal pages.");
        await deps.deletePage(gm);
      }
    }
    return journalRef(target, { duplicate: false, created: false, from_compendium: false });
  }

  /**
   * A handout: a journal of one text page that the server says who may observe
   * (D389) and, when it says so, shows to them. The journal is found by its
   * link and updated; a revoke only takes the ownership back. Only a journal
   * with our link is ever touched.
   */
  async function runShow(id, payload) {
    if (payload.document_type !== "JournalEntry") throw new Refused("not_allowed", "Only JournalEntry documents are allowed.");
    const doc = payload.document;
    const want = checkShowDocument(doc);
    const revoke = payload.revoke === true;
    let showUsers = [];
    if (payload.show_users !== undefined) {
      if (!Array.isArray(payload.show_users) || payload.show_users.length > SHOW_USERS_MAX || payload.show_users.some((u) => typeof u !== "string" || !ID_RE.test(u))) {
        throw new Refused("invalid", "The list of players is malformed.");
      }
      showUsers = payload.show_users;
    }
    needJournalDeps();
    const prior = findJournalByCommand(id);
    if (prior) {
      // Made before, but its answer was lost: it may never have been shown.
      if (payload.show === true) await showOnce(id, prior, showUsers);
      return journalRef(prior, { duplicate: true, created: false, from_compendium: false });
    }
    let target = null;
    if (typeof payload.document_id === "string" && payload.document_id) {
      for (const j of journals()) if (j?.id === payload.document_id) { target = j; break; }
      if (target && !qbFlags(target)?.link) throw new Refused("not_allowed", "That journal was not made by Wayside Table.");
    }
    target = target ?? findJournalByLink(want.link);
    const page = { name: doc.name, type: "text", text: { format: 1, content: clean(doc.html) }, flags: { [FLAG_SCOPE]: { page: true } } };
    if (!target) {
      if (revoke) {
        if (typeof payload.document_id === "string" && payload.document_id) return { document_id: payload.document_id, duplicate: true, created: false, from_compendium: false };
        throw new Refused("foundry_error", "That journal is no longer in this world.");
      }
      const folder = await journalFolder();
      const made = await createJournal({
        name: doc.name,
        ownership: { default: want.default, ...want.users },
        ...(folder ? { folder } : {}),
        pages: [page],
        flags: { [FLAG_SCOPE]: { link: want.link, command: id } },
      });
      if (payload.show === true) await showOnce(id, made, showUsers);
      return journalRef(made, { duplicate: false, created: true, from_compendium: false });
    }
    if (revoke) {
      await updateJournal(target, { ownership: ownershipPatch(target.ownership, want) }, { recursive: false });
    } else {
      // Our page by its flag; by the handout's old name in one made before the
      // flag. Any other page is the GM's own, and is left alone (#1776).
      const ours = pagesOf(target).find((p) => qbFlags(p)?.page === true) ?? pagesOf(target).find((p) => p?.name === target.name);
      await updateJournal(target, { name: doc.name, ownership: ownershipPatch(target.ownership, want) }, { recursive: false });
      if (ours && typeof ours.update === "function") {
        await ours.update({ name: doc.name, "text.content": page.text.content });
      } else if (typeof deps.createPage === "function") {
        await deps.createPage(target, page);
      } else {
        throw new Refused("not_allowed", "This module cannot add journal pages.");
      }
      if (payload.show === true) await showOnce(id, target, showUsers);
    }
    return journalRef(target, { duplicate: false, created: false, from_compendium: false });
  }
  /** Show it once for a command, however often the command is sent: the journal
   *  keeps the id of the last one it was shown for (#1776). */
  async function showOnce(id, journal, users) {
    if (qbFlags(journal)?.shown === id) return;
    await showTo(journal, users);
    try { await deps.updateJournal(journal, { flags: { [FLAG_SCOPE]: { ...qbFlags(journal), shown: id } } }); } catch { log?.debug?.("quest-board | a shown handout could not be marked"); }
  }
  async function showTo(journal, users) {
    if (typeof deps.showJournal !== "function") throw new Refused("not_allowed", "This module cannot show journals.");
    await deps.showJournal(journal, users);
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
    if (isObj(doc.prototypeToken)) data.prototypeToken = { texture: { src: doc.prototypeToken.texture.src } };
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
        if (isObj(doc.prototypeToken)) data.prototypeToken = { ...(isObj(data.prototypeToken) ? data.prototypeToken : {}), texture: { ...(isObj(data.prototypeToken?.texture) ? data.prototypeToken.texture : {}), src: doc.prototypeToken.texture.src } };
        fromPack = true;
      } // else: pack or entry absent in this world, use the document
    }
    const actor = await createActor(data);
    if (!actor) throw new Refused("foundry_error", "Foundry didn't create the actor.");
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

  // Show a map to this GM (#689, D383): Scene#view() on this client, which
  // moves no player. Never activate(): that is the one thing that would.
  async function runView(payload) {
    const sceneId = payload.scene_id;
    if (typeof sceneId !== "string" || !ID_RE.test(sceneId)) throw new Refused("invalid", "The command has no scene.");
    if (!deps.viewScene) throw new Refused("not_allowed", "This module can't show a scene.");
    if (!(await deps.viewScene(sceneId))) throw new Refused("foundry_error", "That scene isn't in this world.");
    return { document_id: sceneId };
  }

  /** Where a scene's middle is, in canvas pixels: the scene rectangle inside its
   *  padding (`dimensions`), or its width and height when those are all it has. */
  function centreOf(scene) {
    const d = scene?.dimensions;
    if (isObj(d) && [d.sceneX, d.sceneY, d.sceneWidth, d.sceneHeight].every(isNum)) {
      return { x: Math.round(d.sceneX + d.sceneWidth / 2), y: Math.round(d.sceneY + d.sceneHeight / 2) };
    }
    if (isNum(scene?.width) && isNum(scene?.height)) {
      return { x: Math.round(scene.width / 2), y: Math.round(scene.height / 2) };
    }
    return null;
  }
  const tokensOf = (scene) => Array.from(scene?.tokens?.contents ?? scene?.tokens ?? []);

  /**
   * Put the actor's token, hidden, in the middle of the scene this GM is
   * viewing (D384). A new token on every send; the one exception is a retry of
   * the same command, found by its command flag, which never adds a second.
   * Never activates the scene and never moves a player. Returns the extra
   * result fields: { placed, scene_id, scene_name }, or { placed: false } with
   * no scene viewed.
   */
  async function placeOnScene(id, actor) {
    const scene = typeof deps.viewedScene === "function" ? deps.viewedScene() : null;
    if (!scene || typeof deps.placeToken !== "function") return { placed: false };
    const here = { placed: true, scene_id: String(scene.id), scene_name: String(scene.name ?? "").slice(0, 200) };
    if (tokensOf(scene).some((t) => qbFlags(t)?.command === id)) return here;
    const centre = centreOf(scene);
    if (!centre) throw new Refused("foundry_error", "The scene has no size to put a token in.");
    await deps.placeToken(scene, actor, { x: centre.x, y: centre.y, hidden: true, flags: { [FLAG_SCOPE]: { command: id } } });
    return here;
  }

  async function run(id, kind, payload) {
    if (!isObj(payload)) throw new Refused("invalid", "The command has no payload.");
    if (kind === VIEW_KIND) return runView(payload);
    if (kind === SHOW_KIND) return runShow(id, payload);
    const out = await runActor(id, kind, payload);
    if (payload.place_token !== true || !(kind === "create_actor" || kind === "update_actor")) return out;
    const actor = getActor(out.document_id);
    if (!actor) return { ...out, placed: false };
    return { ...out, ...(await placeOnScene(id, actor)) };
  }

  async function runActor(id, kind, payload) {
    if (CHARACTER_KINDS.includes(kind)) {
      // Character sheets (#1249) are applied by their own module, which is
      // handed the same dependencies; without it the kind is refused.
      if (!deps.characters) throw new Refused("not_allowed", "This module can't apply character sheets.");
      return deps.characters.run(id, kind, payload);
    }
    if (JOURNAL_KINDS.includes(kind)) return runJournal(id, kind, payload);
    if (payload.document_type !== undefined && payload.document_type !== "Actor") {
      throw new Refused("not_allowed", "Only Actor documents are allowed.");
    }
    const doc = payload.document;
    const link = checkDocument(doc, origin);

    // Applied once: the command flag is world data, so this survives a reload
    // and a handoff to another GM's browser.
    const prior = findByCommand(id);
    if (kind === "create_actor") {
      if (prior) return done(prior);
      const linked = findByLink(link);
      if (linked) return done(linked);
      return create(id, payload, doc, link);
    }

    // update_actor: only name, img, the token's picture and system are ever written.
    if (typeof payload.document_id !== "string" || !payload.document_id) {
      throw new Refused("invalid", "The update has no document id.");
    }
    if (prior) return done(prior); // this very command already ran (created the replacement)
    let target = getActor(payload.document_id);
    if (target && !qbFlags(target)) {
      throw new Refused("not_allowed", "Wayside Table didn't make that actor.");
    }
    target = target ?? findByLink(link);
    if (!target) return create(id, payload, doc, link); // created: true; the server moves the link
    const patch = { name: doc.name };
    if (doc.img) patch.img = doc.img;
    // The token's picture is the one token field Wayside Table ever sets.
    if (isObj(doc.prototypeToken)) patch["prototypeToken.texture.src"] = doc.prototypeToken.texture.src;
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
   * is the `result` frame to send; never throws. Null for a frame with no id,
   * one already running, or a run that stopped because the link moved on.
   */
  async function apply(frame) {
    const id = frame?.id;
    const kind = frame?.kind;
    if (typeof id !== "string" || !id) return null;
    if (inFlight.has(id)) { resent.set(id, frame); return null; }
    inFlight.add(id);
    log.debug(`quest-board | command ${id} ${typeof kind === "string" ? kind : "?"}`);
    try {
      let outcome = await attempt(id, kind, frame);
      // Stopped, but this browser got the link back and was sent the command
      // again meanwhile: it goes on from where the first run stopped.
      while (!outcome && resent.has(id)) {
        const next = resent.get(id);
        resent.delete(id);
        outcome = await attempt(id, next.kind, next);
      }
      return outcome;
    } finally {
      inFlight.delete(id);
      resent.delete(id);
    }
  }

  /** One run of a command: its outcome, or null when it stopped part-way. */
  async function attempt(id, kind, frame) {
    try {
      if (!KINDS.includes(kind)) throw new Refused("not_allowed", "That kind of command isn't allowed.");
      const result = await run(id, kind, frame.payload);
      return { frame: { type: "result", id, ok: true, result }, kind, ok: true, result };
    } catch (err) {
      // Not an answer: whoever holds the link now has been sent the command.
      if (err instanceof Stopped) return null;
      const code = err instanceof Refused ? err.code : "foundry_error";
      const text = String(err instanceof Refused ? err.message : (err?.message ?? "Foundry couldn't apply this.")).slice(0, ERROR_MAX);
      log.debug(`quest-board | command ${id} refused: ${code}`);
      return { frame: { type: "result", id, ok: false, error_code: code, error: text }, kind, ok: false, error: text };
    }
  }

  return { apply };
}

/** The `scene_activated` event frame for an updateScene change, or null. */
export function sceneEvent(scene, change) {
  if (!scene || !change || change.active !== true) return null;
  return { type: "event", name: "scene_activated", data: { id: scene.id, name: String(scene.name ?? "").slice(0, 200) } };
}
