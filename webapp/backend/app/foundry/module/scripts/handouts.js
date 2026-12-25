// What the GM shows the players in Foundry, reported to Wayside Table (#1382,
// D389). Contract: docs/design/foundry-push.md, "Handouts". No Foundry globals
// in here.
//
// Core 14 has no hook for "Show players". The dialog calls
// `Journal.show(doc, { users, force })` (a JournalEntry or a page) or
// `Journal.showImage(src, { users, title, ... })`, and an image popout's share
// button calls `ImagePopout#shareImage(options)`. `wrapShows` wraps those three
// and reports only after the original succeeded.
//
// Only a show to EVERYONE is reported: a handout shown to one or two players was
// not shown at the table. A journal Wayside Table made (it carries our link flag)
// is never reported back: that would loop. An image goes as an `https:` address
// only; a path inside the world is dropped and the image goes by its title.

import { publicHtml } from "./publicText.js";

export const TEXT_MAX = 20000;
export const TITLE_MAX = 200;
export const IMAGE_MAX = 500;
const FLAG_SCOPE = "quest-board";

const ENTITIES = { "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'", "&nbsp;": " " };

/** HTML as plain paragraphs: what the players can't see goes first, then block
 *  ends become blank lines, and tags and entities go. */
export function htmlToText(html) {
  if (typeof html !== "string") return "";
  return publicHtml(html)
    .replace(/<\s*br\s*\/?>/gi, "\n")
    .replace(/<\/\s*(p|div|h[1-6]|li|blockquote)\s*>/gi, "\n\n")
    .replace(/<[^>]*>/g, "")
    .replace(/&(amp|lt|gt|quot|#39|nbsp);/g, (m) => ENTITIES[m])
    .replace(/[ \t]+/g, " ")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

const httpsOnly = (src) => (typeof src === "string" && /^https:\/\/[^\s<>"']+$/i.test(src) && src.length <= IMAGE_MAX ? src : null);
const pagesOf = (doc) => Array.from(doc?.pages?.contents ?? doc?.pages ?? []);
export const OBSERVER = 2;
const INHERIT = -1;

/** The default ownership a player gets on a page: its own, or its journal's
 *  when it inherits (-1). Unknown is NONE, never visible. */
function effectiveDefault(page, journal) {
  const own = page?.ownership?.default;
  if (typeof own === "number" && own !== INHERIT) return own;
  const parent = journal?.ownership?.default;
  return typeof parent === "number" ? parent : 0;
}
const isOurs = (doc) => Boolean(doc?.flags?.[FLAG_SCOPE]?.link || doc?.parent?.flags?.[FLAG_SCOPE]?.link);

/**
 * Only what the players can observe is reported. A page counts only when its
 * effective default ownership (its own, or its journal's when it inherits) is
 * at least OBSERVER. Core's "Show players" dialog passes `force: true`, which
 * shows the document whatever its ownership; whether that also opens a page
 * with no default observer is not something core's code settles, so it is not
 * relied on: GM-only text never reaches Wayside Table.
 *
 * deps: send(frame), isHolder(), log { debug }, observer (the level of
 * CONST.DOCUMENT_OWNERSHIP_LEVELS.OBSERVER, 2 when not given), playerIds()
 * (the world's non-GM user ids; a show naming all of them is to everyone)
 * Each method returns the frame it sent, or null when it sent nothing.
 */
export function createHandouts(deps) {
  const { send, isHolder, log } = deps;
  const observer = typeof deps.observer === "number" ? deps.observer : OBSERVER;

  /** No users named, or every player named: core 14's "All players" names
   *  every other user rather than none. */
  function toEveryone(opts) {
    const users = opts?.users;
    if (!Array.isArray(users) || !users.length) return true;
    const players = typeof deps.playerIds === "function" ? deps.playerIds() : [];
    return players.length > 0 && players.every((id) => users.includes(id));
  }

  function emit(data) {
    if (!isHolder()) return null;
    const frame = { type: "event", name: "handout_shown", data };
    send(frame);
    log.debug("quest-board | handout reported");
    return frame;
  }

  return {
    /** Journal.show(doc, opts): a JournalEntry, or one page of it. */
    entry(doc, opts = {}) {
      if (!doc || isOurs(doc)) return null;
      if (!toEveryone(opts)) return null;
      const name = doc.documentName;
      if (name !== "JournalEntry" && name !== "JournalEntryPage") return null;
      const journal = name === "JournalEntryPage" ? doc.parent : doc;
      const all = name === "JournalEntryPage" ? [doc] : pagesOf(doc);
      const pages = all.filter((p) => effectiveDefault(p, journal) >= observer);
      const title = String((name === "JournalEntryPage" ? doc.name || doc.parent?.name : doc.name) ?? "").slice(0, TITLE_MAX);
      const text = pages
        .filter((p) => p?.type === "text")
        .map((p) => htmlToText(p.text?.content))
        .filter(Boolean)
        .join("\n\n")
        .slice(0, TEXT_MAX);
      const image = httpsOnly(pages.find((p) => p?.type === "image")?.src);
      if (!title.trim() || (!text && !image)) return null;
      return emit({ kind: "journal", title, text, image });
    },
    /** Journal.showImage(src, opts) and ImagePopout#shareImage. */
    image(src, opts = {}) {
      if (!toEveryone(opts)) return null;
      const title = String(opts?.title || opts?.caption || "An image").slice(0, TITLE_MAX);
      return emit({ kind: "image", title, text: "", image: httpsOnly(src) });
    },
  };
}

function wrap(target, name, make) {
  const original = target?.[name];
  if (typeof original !== "function" || original.__qbWrapped) return false;
  const wrapped = make(original);
  wrapped.__qbWrapped = true;
  target[name] = wrapped;
  return true;
}

/** Report after the original resolves; a throw in the report never reaches the GM. */
function after(result, report) {
  const run = () => {
    try { report(); } catch { /* reporting is best effort */ }
  };
  if (result && typeof result.then === "function") return result.then((v) => { run(); return v; });
  run();
  return result;
}

/**
 * Wrap the three "show" paths. `core` is { Journal, ImagePopout } (the
 * classes, not instances); either may be missing. Returns how many were wrapped.
 * CHECK in main.js: where core 14 exposes them.
 */
export function wrapShows(core, handouts) {
  let wrapped = 0;
  if (wrap(core.Journal, "show", (orig) => function (doc, opts) {
    return after(orig.call(this, doc, opts), () => handouts.entry(doc, opts));
  })) wrapped += 1;
  if (wrap(core.Journal, "showImage", (orig) => function (src, opts) {
    return after(orig.call(this, src, opts), () => handouts.image(src, opts));
  })) wrapped += 1;
  if (wrap(core.ImagePopout?.prototype, "shareImage", (orig) => function (options = {}) {
    return after(orig.call(this, options), () => {
      handouts.image(options.image ?? this.options?.src, {
        users: options.users,
        title: options.title ?? this.options?.window?.title,
        caption: options.caption ?? this.options?.caption,
      });
    });
  })) wrapped += 1;
  return wrapped;
}
