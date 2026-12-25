// Wayside Table for Foundry VTT (v14 only). GMs only: a non-GM gets the settings
// registered at init and nothing else, and never opens a socket.
// Contract: docs/design/foundry-connection.md, "The socket" and "The module".
//
// V14 API names marked "CHECK" below were written from the v13/v14 docs and
// the #4 test, not run against the live instance.

import { QB } from "./config.js"; // generated per server by the backend
import { createLink, State } from "./link.js";
import { createApplier, sceneEvent } from "./apply.js";
import { createWhispers } from "./whispers.js";
import { createMembers } from "./members.js";
import { createScenes, renamed } from "./scenes.js";
import { createCombat } from "./combat.js";
import { createClock, readDate, DEFAULT_CALENDAR_NAME } from "./clock.js";
import { createHandouts, wrapShows } from "./handouts.js";
import { createPortraits, readPortraitInBrowser } from "./portrait.js";
import { createCharacters } from "./character.js";
import { createCharacterApplier, LOOKUP_PACKS, SUBCLASS_PACK } from "./sheets.js";
import { LOOKUP_PACKS_5E } from "./sheets5e.js";
import { findInPack, lookupPackIds, warmPacks } from "./packs.js";
import { createPlay } from "./play.js";
import { pairingView, messageKeyToShow } from "./form.js";
import { keybindingSpec, syncButton } from "./bookmark.js";

const ID = "quest-board";

let link = null;
let lastState = { status: State.NOT_CONNECTED, heldBy: null, message: "", messageKey: "" };
let formApp = null;

const t = (key, data) => (data ? game.i18n.format(key, data) : game.i18n.localize(key));
/** An actor's purse, for the coins of a ledger change: both ways or none. */
function purseOf(actor) {
  const purse = actor.inventory;
  if (typeof purse?.addCoins !== "function" || typeof purse?.removeCoins !== "function") throw new Error("This actor has no purse.");
  return purse;
}
const camel = (s) => s.charAt(0).toUpperCase() + s.slice(1);
// While a command is being applied, the server hears it is still in hand this
// often (its own wait for an answer is 60 s).
const PROGRESS_MS = 15000;
// How long after the world is ready the compendium indexes start warming, so
// the world's own start-up goes first.
const WARM_DELAY_MS = 5000;

function statusText(state) {
  switch (state.status) {
    case State.CONNECTED: return t("QUESTBOARD.Status.Connected");
    case State.WAITING:
      return state.heldBy
        ? t("QUESTBOARD.Status.WaitingHeld", { name: state.heldBy })
        : t("QUESTBOARD.Status.Waiting");
    case State.CONNECTING: return t("QUESTBOARD.Status.Connecting");
    default: return t("QUESTBOARD.Status.NotConnected");
  }
}

// The marker's one word: no "held by", which lives in its title instead.
function shortStatusText(state) {
  return state.status === State.WAITING ? t("QUESTBOARD.Status.Waiting") : statusText(state);
}

// Messages from the server are shown as sent; ours come from lang/en.json.
function messageText(state, token) {
  if (state.message) return state.message;
  const key = messageKeyToShow({ token, state });
  return key ? t(`QUESTBOARD.Message.${camel(key)}`) : "";
}

function registerSettings() {
  // The token must not be readable by players, so it is per user, not "world".
  // "user" scope is the v13+ per-user store; fall back to "client" as in the #4 test.
  const token = { name: "Pairing token", scope: "user", config: false, type: String, default: "" };
  const campaign = { name: "Paired campaign", scope: "user", config: false, type: String, default: "" };
  let scope = "user";
  try {
    game.settings.register(ID, "token", token);
  } catch (err) {
    console.warn(`${ID} | "user" scope unavailable, using "client"`);
    scope = "client";
    game.settings.register(ID, "token", { ...token, scope });
  }
  game.settings.register(ID, "campaign", { ...campaign, scope });

  game.settings.registerMenu(ID, "connect", {
    name: "QUESTBOARD.Menu.Name",
    label: "QUESTBOARD.Menu.Label",
    hint: "QUESTBOARD.Menu.Hint",
    icon: "fa-solid fa-link",
    type: ConnectForm,
    restricted: true,
  });
}

// CHECK: foundry.applications.api.ApplicationV2 and HandlebarsApplicationMixin
// are the v13+ names; DEFAULT_OPTIONS / PARTS / _prepareContext / _onRender
// follow the v13 ApplicationV2 documentation.
const { ApplicationV2, HandlebarsApplicationMixin } = foundry.applications.api;

class ConnectForm extends HandlebarsApplicationMixin(ApplicationV2) {
  static DEFAULT_OPTIONS = {
    id: "quest-board-connect",
    classes: ["quest-board"],
    tag: "div",
    window: { title: "QUESTBOARD.Title", icon: "fa-solid fa-link", resizable: false },
    position: { width: 420 },
    actions: {
      pair: ConnectForm.#onPair,
      forget: ConnectForm.#onForget,
    },
  };

  static PARTS = {
    body: { template: `modules/${ID}/templates/connect.hbs` },
  };

  async _prepareContext() {
    const token = game.settings.get(ID, "token");
    const view = pairingView({ token, campaign: game.settings.get(ID, "campaign") });
    return {
      status: lastState.status,
      statusText: statusText(lastState),
      message: messageText(lastState, token),
      ...view,
    };
  }

  _onFirstRender(context, options) {
    super._onFirstRender?.(context, options);
    formApp = this;
  }

  _onClose(options) {
    super._onClose?.(options);
    if (formApp === this) formApp = null;
  }

  _onRender(context, options) {
    super._onRender?.(context, options);
    const input = this.element.querySelector("#qb-code");
    input?.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        this.#pair();
      }
    });
  }

  #pair() {
    const input = this.element.querySelector("#qb-code");
    const raw = input?.value ?? "";
    if (input) input.value = ""; // the code is never kept
    link.pair(raw);
  }

  static #onPair() { this.#pair(); }
  static #onForget() { link.forget(); }
}

// ---- The indicator under the players list --------------------------------

function renderIndicator() {
  // CHECK: v14's players list element id. v13 renders `#players`; the hook is
  // "renderPlayers" in v13. If v14 renamed either, only this function and the
  // hook name below need changing.
  // Foundry 14's players list (templates/ui/players.hbs): #players holds
  // #players-inactive and #players-active, whose last child is the narrow
  // #performance-stats row (Latency, FPS, expand). The marker gets a full-width
  // row of its own just above that row; inside it, it was cut to "Quest ...".
  const players = document.getElementById("players");
  if (!players) return;
  const host = document.getElementById("players-active") ?? players;
  const stats = document.getElementById("performance-stats");
  let el = document.getElementById("quest-board-indicator");
  if (!el) {
    el = document.createElement("div");
    el.id = "quest-board-indicator";
    el.className = "qb-indicator";
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
    const dot = document.createElement("span");
    dot.className = "qb-dot";
    dot.setAttribute("aria-hidden", "true");
    const label = document.createElement("span");
    label.className = "qb-label";
    el.append(dot, label);
    // CHECK: appended as the last child of #players. If v14's list is a grid or
    // a flex row, the indicator must still span the box (see .qb-indicator);
    // confirm in Foundry that it takes the full width on one line.
    if (stats && stats.parentElement === host) host.insertBefore(el, stats);
    else host.appendChild(el);
  }
  el.querySelector(".qb-dot").className = `qb-dot qb-${lastState.status}`;
  // The line says "Wayside Table: Connected" (or Waiting, without who holds it);
  // the full sentence is the accessible name and the hover title.
  const full = `${t("QUESTBOARD.Indicator.Label")}: ${statusText(lastState)}`;
  el.querySelector(".qb-label").textContent =
    `${t("QUESTBOARD.Indicator.Label")}: ${shortStatusText(lastState)}`;
  el.setAttribute("aria-label", full);
  el.title = full;
}

function onChange(state) {
  lastState = state;
  renderIndicator();
  formApp?.render();
}

// ---- Wiring ---------------------------------------------------------------

Hooks.once("init", registerSettings);

// Anyone may mark a moment (D361): a keybinding with no default key, set in
// Configure Controls. It needs no script permission, unlike the macro.
Hooks.once("init", () => {
  try {
    // CHECK: game.keybindings.register(namespace, action, data) is the v13 shape.
    game.keybindings.register(
      ID,
      "bookmark",
      keybindingSpec({ t, press: () => pressBookmark() }),
    );
  } catch {
    console.debug(`${ID} | the bookmark keybinding could not be registered`);
  }
});

// The play record's bookmark: any user may press it (D361, #1382). The holder
// records it; anyone else hands it to the holder over
// the module's socket channel.
const SOCKET = `module.${ID}`;

function makePlay(log, canSend, send) {
  return createPlay({
    now: () => Date.now(),
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
    canSend,
    send,
    emit: (payload) => game.socket.emit(SOCKET, payload),
    getProperty: (doc, path) => foundry.utils.getProperty(doc, path),
    // CHECK: fromUuidSync resolves an "Actor.<id>" or a token's actor UUID in memory.
    nameOf: (uuid) => fromUuidSync(uuid)?.name ?? null,
    // CHECK: against a live pf2e world. True only for a token the players can
    // see whose name they can see; an actor counts through its active token,
    // and one with no token on the scene is treated as not seen.
    // A token: seen when it isn't hidden and its name is shown (nameOf then
    // gives the token's own name). An actor: seen only when it has active
    // tokens and every one of them is visible, shows its name, and shows the
    // actor's real name (a token renamed "Hooded figure" over "The mayor"
    // must not let the real name through).
    nameSeen: (uuid) => {
      const doc = fromUuidSync(uuid);
      if (!doc) return false;
      const shown = (t) => Boolean(t) && !t.hidden && t.playersCanSeeName !== false;
      if (doc.documentName === "Token") return shown(doc);
      const tokens = (doc.getActiveTokens?.() ?? []).map((t) => t?.document ?? t);
      // No token on the scene: a player's character is still a name the table
      // knows (it can speak from the sidebar); any other actor is not seen.
      if (tokens.length === 0) return doc.hasPlayerOwner === true;
      return tokens.every((t) => shown(t) && t.name === doc.name);
    },
    // CHECK: against a live pf2e world. The names on the viewed scene the
    // players can't see: a hidden token's, a token whose name isn't shown, and
    // the actor behind a token renamed over it. A name some visible token
    // shows, or a player's character's, is known to the table and left out.
    unseenNames: () => {
      const scene = canvas?.scene ?? game.scenes?.active;
      const hidden = new Map();
      const known = new Set();
      for (const a of game.actors ?? []) {
        if (a?.hasPlayerOwner && typeof a.name === "string") known.add(a.name.toLowerCase());
      }
      for (const t of scene?.tokens ?? []) {
        const actor = t?.actor;
        const names = [t?.name, actor?.name].filter((n) => typeof n === "string" && n.trim());
        if (actor?.hasPlayerOwner) continue;
        if (!t.hidden && t.playersCanSeeName !== false) {
          if (typeof t.name === "string") known.add(t.name.toLowerCase());
          if (actor?.name && actor.name !== t.name) hidden.set(actor.name.toLowerCase(), actor.name);
        } else {
          for (const n of names) hidden.set(n.toLowerCase(), n);
        }
      }
      return [...hidden].filter(([k]) => !known.has(k)).map(([, n]) => n).slice(0, 200);
    },
    userName: (id) => game.users.get(id)?.name ?? null,
    currentUser: () => ({ id: game.user.id, name: game.user.name, isGM: game.user.isGM }),
    isGM: (id) => game.users.get(id)?.isGM === true,
    gmPresent: () => game.users.some((u) => u.isGM && u.active),
    randomId: () => foundry.utils.randomID(),
    onCapture: () => renderBookmarkButton(),
    log,
  });
}

// ---- Mark this moment: the keybinding and the chat panel's button -----------

let currentPlay = null;

function pressBookmark() {
  if (!currentPlay?.capturing) return;
  if (currentPlay.bookmark()) ui.notifications?.info(t("QUESTBOARD.Bookmark.Marked"));
  else ui.notifications?.warn(t("QUESTBOARD.Bookmark.NotMarked"));
}

// The button sits in the chat panel's controls for every user while capture is on.
// CHECK: v13's ChatLog renders `#chat-controls`, with the buttons in
// `.control-buttons`; v14 may name them differently. Confirm in Foundry.
function renderBookmarkButton() {
  const root =
    document.querySelector("#chat-controls .control-buttons") ??
    document.getElementById("chat-controls");
  syncButton({
    root,
    doc: document,
    capturing: currentPlay?.capturing === true,
    label: t("QUESTBOARD.Bookmark.ButtonLabel"),
    press: pressBookmark,
  });
}

// A world macro that presses it, made once by the active GM.
async function ensureBookmarkMacro() {
  if (game.users.activeGM?.id !== game.user.id) return;
  if (game.macros.some((m) => m.getFlag(ID, "bookmark"))) return;
  try {
    await Macro.create({
      name: t("QUESTBOARD.Bookmark.MacroName"),
      type: "script",
      img: "icons/svg/book.svg",
      command: `game.modules.get("${ID}").api.bookmark();`,
      // CHECK: 2 is OBSERVER; a player also needs the "Use Script Macros" permission to run it.
      ownership: { default: 2 },
      flags: { [ID]: { bookmark: true } },
    });
  } catch {
    console.debug(`${ID} | the bookmark macro could not be made`);
  }
}

Hooks.once("ready", () => {
  const log = { debug: (msg) => console.debug(msg) };

  // Every user can mark a moment; only the holder's browser records it.
  let play = makePlay(log, () => false, () => {});
  currentPlay = play;
  game.modules.get(ID).api = { bookmark: (label) => play.bookmark(label) };
  // The other clients hear from the holder over this channel, and so does the
  // holder from them, for every user: a player's bookmark and the button's
  // visibility both ride on it.
  game.socket.on(SOCKET, (payload, senderId) => play.onSocket(payload, senderId));
  Hooks.on("renderChatLog", renderBookmarkButton);
  play.ask();

  // Only a full Gamemaster holds a link (the server refuses anyone else).
  if (game.user.role !== 4) return;

  // Warm the compendium indexes a character send looks things up in, in the
  // background and one at a time (rc2 live check: the first lookup in a session
  // waited about 54 s for dnd5e's equipment24 index). A send that comes first
  // shares the same load; a system with no character adapter warms nothing.
  const warmIds = lookupPackIds(game.system?.id, { pf2e: LOOKUP_PACKS, pf2eSubclass: SUBCLASS_PACK, dnd5e: LOOKUP_PACKS_5E });
  if (warmIds.length) {
    setTimeout(() => {
      warmPacks(warmIds, (id) => game.packs.get(id)).catch(() => {});
    }, WARM_DELAY_MS);
  }

  // Character sheets (#1249): the watcher and the applier share one world.
  const characters = createCharacters({
    actors: () => game.actors.contents ?? Array.from(game.actors),
    getActor: (id) => game.actors.get(id) ?? null,
    getProperty: (doc, path) => foundry.utils.getProperty(doc, path),
    send: (frame) => link.send(frame),
    isHolder: () => link?.isHolder === true,
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
    log,
  });
  const characterApplier = createCharacterApplier({
    isHolder: () => link?.isHolder === true,
    actors: () => game.actors,
    getActor: (id) => game.actors.get(id) ?? null,
    createActor: (data) => Actor.create(data),
    updateActor: (actor, patch) => actor.update(patch),
    fromCompendium: async (pack, id) => {
      const doc = await game.packs.get(pack)?.getDocument(id);
      return doc ? doc.toObject() : null;
    },
    // Measured on a pf2e world (#1443): one getDocuments per pack, not one
    // getDocument per entry (2.7 s against 135 s for a character's 21).
    fromCompendiumMany: async (pack, ids) => {
      const docs = await game.packs.get(pack)?.getDocuments({ _id__in: ids });
      return (docs ?? []).map((d) => d.toObject());
    },
    actorItems: (actor) => actor.items,
    // CHECK: createEmbeddedDocuments("Item", data) returns the created items.
    createItems: (actor, data) => actor.createEmbeddedDocuments("Item", data),
    updateItem: (item, patch) => item.update(patch),
    deleteItems: (actor, ids) => actor.deleteEmbeddedDocuments("Item", ids),
    readBuild: (actor, spec) => characters.readBuild(actor, spec),
    // A linked character's portrait (#1464) is a picture link of this Wayside Table.
    origin: QB.origin,
    getProperty: (doc, path) => foundry.utils.getProperty(doc, path),
    // D370: while a character is applied, a pf2e choice prompt (a rogue's
    // racket, Natural Ambition's feat) whose option matches a name the sheet
    // chose is answered with it. Measured on foundry-dev (pf2e 8.7): clicking
    // the option's `.select-button` resolves PickAThingPrompt and the choice
    // is granted. A prompt with no match is left for the GM.
    // CHECK: a searchable-dropdown prompt (Versatile Human's general feat) has
    // no buttons; it is left for the GM until that form is handled.
    answerPrompts: (names) => {
      const want = new Set(names.map((n) => n.replace(/[’‘]/g, "'").trim().toLowerCase()));
      if (!want.size) return () => {};
      const id = Hooks.on("renderPickAThingPrompt", (app, element) => {
        const root = element instanceof HTMLElement ? element : (element?.[0] ?? app?.element);
        const buttons = root ? Array.from(root.querySelectorAll("button.select-button")) : [];
        const hit = buttons.find((b) => want.has(b.textContent.replace(/[’‘]/g, "'").trim().toLowerCase()));
        if (hit) hit.click();
      });
      return () => Hooks.off("renderPickAThingPrompt", id);
    },
    // D370: only when items are about to be made, which is when pf2e may ask.
    onBuilding: (name) => ui.notifications?.info(t("QUESTBOARD.Sheet.Adding", { name: name || "the character" })),
    // The party ledger's coins on a pf2e character (#1464): pf2e keeps coins as
    // treasure items, and its own inventory API makes change.
    // CHECK: pf2e 8.x `actor.inventory.addCoins` / `removeCoins` (the latter
    // returns false when the purse can't pay).
    // Without both, nothing is taken or given: a purse half changed is worse.
    addCoins: async (actor, coins) => purseOf(actor).addCoins(coins),
    removeCoins: async (actor, coins) => (await purseOf(actor).removeCoins(coins)) === true,
    // By name, from the pack's default index (packs.js: never `fields`, which
    // rebuilt dnd5e's equipment24 index for 44–50 s on a cold send).
    // With { type }, only an entry of that item type (or one of those) counts:
    // dnd5e's origins24 holds species, backgrounds and their features (#1399).
    findInPack: (packId, name, opts = {}) => findInPack(game.packs.get(packId), name, opts),
  });

  const applier = createApplier({
    characters: characterApplier,
    actors: () => game.actors,
    getActor: (id) => game.actors.get(id) ?? null,
    // CHECK: Actor.create(data) returns the document; v14 may want { renderSheet: false }.
    createActor: (data) => Actor.create(data),
    // CHECK: Document#update(changes) with plain name/img/system keys.
    updateActor: (actor, patch) => actor.update(patch),
    // CHECK: game.packs.get(id).getDocument(entryId) then toObject(); pack ids like "pf2e.pathfinder-bestiary".
    // Generic fallback (#10): the world's NPC type and our journals.
    actorTypes: () => game.documentTypes?.Actor ?? [],
    journals: () => game.journal ?? [],
    fromUuid: (uuid) => fromUuid(uuid),
    // Show a map to this GM only (#689, D383): view(), never activate().
    // CHECK: Scene#view() makes it the scene this client is looking at, and
    // moves no other user.
    viewScene: async (id) => {
      const scene = game.scenes.get(id);
      if (!scene) return false;
      await scene.view();
      return true;
    },
    // Send to the live scene (D384, #152): the map this GM is looking at, never
    // one made active. CHECK: canvas.scene (v13/v14), game.scenes.viewed as the fallback.
    viewedScene: () => canvas?.scene ?? game.scenes?.viewed ?? null,
    // A hidden Token from the actor's prototype, centred on (x, y). CHECK:
    // Actor#getTokenDocument(data) and Scene#createEmbeddedDocuments("Token"),
    // scene.grid.size for the cell size in v13/v14.
    placeToken: async (scene, actor, { x, y, hidden, flags }) => {
      const made = await actor.getTokenDocument({ hidden, flags });
      const data = made.toObject();
      delete data._id;
      const cell = scene.grid?.size ?? scene.dimensions?.size ?? 100;
      data.x = Math.round(x - ((data.width ?? 1) * cell) / 2);
      data.y = Math.round(y - ((data.height ?? 1) * cell) / 2);
      data.hidden = hidden;
      const [token] = await scene.createEmbeddedDocuments("Token", [data]);
      return token;
    },
    // CHECK: JournalEntry.create(data) with pages, ownership and a folder id.
    createJournal: (data) => JournalEntry.create(data),
    updateJournal: (journal, patch, options) => journal.update(patch, options),
    // The folder is made once, by name, and only ever holds our journals.
    journalFolder: async () => {
      // A world paired before the rename has it as "Quest Board" (#1799): that one is used on.
      const named = (name) => game.folders?.find((f) => f.type === "JournalEntry" && f.name === name);
      const found = named("Wayside Table") ?? named("Quest Board");
      if (found) return found.id;
      const made = await Folder.create({ name: "Wayside Table", type: "JournalEntry" });
      return made?.id ?? null;
    },
    // Wiki pages as journals (#13): a page added to, or removed from, our journal.
    createPage: (journal, data) => journal.createEmbeddedDocuments("JournalEntryPage", [data]),
    deletePage: (page) => page.delete(),
    // This Wayside Table's own address, for the picture links it sends (#150).
    origin: QB.origin,
    // Handouts and "Previously on..." (D389, D390). CHECK: core 14's
    // foundry.documents.collections.Journal.show(doc, { users, force }),
    // read from core: it emits "showEntry" to the listed users (or everyone) and
    // each client renders it only if its user may observe it, since force is
    // false. An empty list shows it to everyone who can.
    showJournal: (journal, users) =>
      foundry.documents.collections.Journal.show(journal, { force: false, users: users ?? [] }),
    // CHECK: core's HTML cleaning; absent in some versions, then html passes as is.
    cleanHtml: (html) => (foundry.utils.cleanHTML ? foundry.utils.cleanHTML(html) : html),
    fromCompendium: async (pack, id) => {
      const doc = await game.packs.get(pack)?.getDocument(id);
      return doc ? doc.toObject() : null;
    },
    log,
  });

  const whispers = createWhispers({
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
    isHolder: () => link?.isHolder === true,
    // Never players: GM users only.
    gmIds: () => game.users.filter((u) => u.isGM).map((u) => u.id),
    gmPresent: () => game.users.some((u) => u.isGM && u.active),
    // CHECK: ChatMessage.create({ content, whisper: [userIds] }) is the v13 shape.
    createMessage: (data) => ChatMessage.create(data),
    t,
    log,
  });

  async function onCommand(frame) {
    const name = typeof frame.label === "string" ? frame.label : "";
    // `created_at` is optional on the frame; without it a command counts as fresh.
    const queuedAt = Date.parse(frame.created_at ?? "");
    const waitedMs = Number.isNaN(queuedAt) ? 0 : Math.max(0, Date.now() - queuedAt);
    // A character's build can take a while, and Foundry may stop to ask the GM
    // a question (a racket, a feat's choice): tell the server the command is
    // still being applied so it neither resends nor gives up (#1443). The GM's
    // notice comes from the applier, only when items are made (D370). An older
    // server ignores the frame.
    const ticker = setInterval(() => link.send({ type: "progress", id: frame.id }), PROGRESS_MS);
    let outcome;
    try { outcome = await applier.apply(frame); } finally { clearInterval(ticker); }
    if (!outcome) return;
    link.send(outcome.frame);
    const { duplicate, created } = outcome.frame.result ?? {};
    whispers.result({ kind: outcome.kind, name, ok: outcome.ok, error: outcome.error, waitedMs, revoke: frame.payload?.revoke === true, duplicate, created });
  }

  const members = createMembers({
    actors: () => game.actors.contents ?? Array.from(game.actors),
    users: () => game.users.map((u) => ({ id: u.id, name: u.name, isGM: u.isGM })),
    getProperty: (doc, path) => foundry.utils.getProperty(doc, path),
    log,
  });

  // A linked character's portrait (#1494): read here, signed in and on
  // Foundry's own origin, for a world whose pictures sit behind a sign-in.
  const portraits = createPortraits({
    getActor: (id) => game.actors.get(id) ?? null,
    allowed: (id) =>
      members.listed(id) || characters.isWatched(id) || Boolean(game.actors.get(id)?.flags?.["quest-board"]?.link),
    origin: () => window.location.origin,
    readPortrait: readPortraitInBrowser,
    send: (frame) => link.send(frame),
    isHolder: () => link?.isHolder === true,
    log,
  });

  // The world's maps (#689): on connect, and when one is made, renamed or deleted.
  const sceneList = createScenes({
    scenes: () => game.scenes.contents ?? Array.from(game.scenes),
    send: (frame) => link.send(frame),
    isHolder: () => link?.isHolder === true,
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
    log,
  });

  // The world's clock (D387), read only: on connect, and when the world time
  // changes, at most once every 10 s. The date is whichever display the world
  // has (clock.js). CHECK: game.time.worldTime, game.time.calendar and the
  // "updateWorldTime" hook are core 14 (helpers/time.mjs); game.pf2e.worldClock
  // is pf2e 8.7's WorldClock instance, and game.pf2e.settings.worldClock its
  // settings (playersCanView).
  const clock = createClock({
    worldTime: () => game.time.worldTime,
    date: () =>
      readDate({
        systemId: game.system?.id,
        worldTime: game.time.worldTime,
        pf2e: () => (game.pf2e?.worldClock ? { dateAsString: game.pf2e.worldClock.dateAsString, playersCanView: game.pf2e.settings?.worldClock?.playersCanView } : null),
        calendar: () => game.time.calendar,
        isDefaultCalendar: (cal) => cal?.name === DEFAULT_CALENDAR_NAME || CONFIG.time?.worldCalendarConfig === foundry.data?.SIMPLIFIED_GREGORIAN_CALENDAR_CONFIG,
        localize: (key) => game.i18n.localize(key),
      }),
    send: (frame) => link.send(frame),
    isHolder: () => link?.isHolder === true,
    now: () => Date.now(),
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
    log,
  });

  // The active combat, read only (#1553, D398): on connect and when a combat or
  // a combatant changes, once for a burst (combat.js). CHECK: game.combats.active
  // (the combat of the viewed scene), and the createCombat, updateCombat,
  // deleteCombat, createCombatant, updateCombatant and deleteCombatant hooks.
  const combatReport = createCombat({
    active: () => game.combats?.active ?? null,
    send: (frame) => link.send(frame),
    isHolder: () => link?.isHolder === true,
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
    log,
  });

  // What the GM shows the players in Foundry (D389). Core 14 has no hook for
  // it, so the three "show" paths are wrapped. CHECK: foundry.documents.collections.Journal
  // and foundry.applications.apps.ImagePopout are where core 14 keeps them.
  const handouts = createHandouts({
    // CHECK: CONST.DOCUMENT_OWNERSHIP_LEVELS.OBSERVER (2).
    observer: CONST.DOCUMENT_OWNERSHIP_LEVELS.OBSERVER,
    send: (frame) => link.send(frame),
    isHolder: () => link?.isHolder === true,
    // Core 14's "Show players" with "All players" names every other user, so a
    // show counts as everyone's when it names every player (v5.3.0-rc1 live check).
    playerIds: () => game.users.filter((u) => !u.isGM).map((u) => u.id),
    log,
  });
  try {
    wrapShows(
      { Journal: foundry.documents.collections.Journal, ImagePopout: foundry.applications.apps.ImagePopout },
      handouts,
    );
  } catch {
    console.debug(`${ID} | the show paths could not be wrapped`);
  }

  function onRequest(frame) {
    if (characters.watch(frame)) return;
    if (play.request(frame)) return;
    if (portraits.request(frame)) return;
    const reply = members.answer(frame);
    if (reply) link.send(reply);
  }

  link = createLink({
    onCommand,
    onRequest,
    onPing: (serverMs) => play.onPing(serverMs),
    onPaired: (campaign) => whispers.paired(campaign),
    onHolder: (isHolder) => { if (!isHolder) { characters.reset(); sceneList.reset(); clock.reset(); combatReport.reset(); } else { sceneList.report(); clock.report(); combatReport.report(); } play.onHolder(isHolder); whispers.holderChanged(isHolder); },
    onLost: () => { characters.reset(); sceneList.reset(); clock.reset(); combatReport.reset(); play.onLost(); whispers.lost(); },
    onStopped: () => { characters.reset(); sceneList.reset(); clock.reset(); combatReport.reset(); play.onStopped(); whispers.stopped(); },
    onUnpaired: (wasHolder) => { characters.reset(); sceneList.reset(); clock.reset(); combatReport.reset(); play.onStopped(); whispers.unpaired(wasHolder); },
    WebSocket: globalThis.WebSocket,
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
    now: () => Date.now(),
    url: QB.server,
    moduleVersion: QB.version,
    isGM: () => game.user.role === 4,
    role: () => game.user.role,
    identity: () => ({
      world: {
        id: game.world.id,
        title: game.world.title,
        system_id: game.system.id,
        system_version: game.system.version,
        core_version: game.version,
      },
      user: { id: game.user.id, name: game.user.name, role: game.user.role },
    }),
    getToken: () => game.settings.get(ID, "token"),
    setToken: (value) => game.settings.set(ID, "token", value),
    setCampaign: (name) => game.settings.set(ID, "campaign", name),
    onChange,
    log,
  });

  // CHECK: "renderPlayers" is the v13 hook for the players list; v14 may name
  // it differently. Rendering at ready as well keeps the indicator visible.
  Hooks.on("renderPlayers", renderIndicator);
  renderIndicator();

  // CHECK: "updateScene" with change.active === true is how a scene becomes the
  // active one; v14 may also offer a dedicated hook. Sent only by the holder.
  Hooks.on("updateScene", (scene, change) => {
    if (!link.isHolder) return;
    const frame = sceneEvent(scene, change);
    if (frame) link.send(frame);
    if (renamed(change)) sceneList.changed();
  });
  Hooks.on("updateWorldTime", () => clock.changed());
  for (const hook of ["createCombat", "updateCombat", "deleteCombat", "createCombatant", "updateCombatant", "deleteCombatant"]) {
    Hooks.on(hook, () => combatReport.changed());
  }
  // Whether the players see a creature's name is its token's setting.
  Hooks.on("updateToken", (_token, change) => {
    if ("displayName" in change || "name" in change) combatReport.changed();
  });
  Hooks.on("createScene", () => sceneList.changed());
  Hooks.on("deleteScene", () => sceneList.changed());

  // The play record: every hook goes through the module, which drops what it
  // sees unless the server asked for events (a session is being played).
  play = makePlay(log, () => link.isHolder, (frame) => link.send(frame));
  currentPlay = play;
  play.ask();
  // Character sheets: play state follows Foundry (the server says whom to
  // watch); embedded changes are separate hooks from the actor's own.
  Hooks.on("updateActor", (actor, change) => characters.onUpdateActor(actor, change));
  for (const hook of ["createItem", "updateItem", "deleteItem"]) {
    Hooks.on(hook, (item) => characters.onItem(item, hook !== "updateItem"));
  }
  for (const hook of ["createActiveEffect", "updateActiveEffect", "deleteActiveEffect"]) {
    Hooks.on(hook, (effect) => characters.onEffect(effect));
  }
  Hooks.on("deleteActor", (actor) => characters.onDeleteActor(actor));
  Hooks.on("createChatMessage", (message) => play.onChat(message));
  Hooks.on("combatStart", (combat, update) => play.onCombatStart(combat, update));
  Hooks.on("updateCombat", (combat, change) => play.onCombatUpdate(combat, change));
  Hooks.on("deleteCombat", (combat) => play.onCombatDelete(combat));
  ensureBookmarkMacro();

  link.start();
});
