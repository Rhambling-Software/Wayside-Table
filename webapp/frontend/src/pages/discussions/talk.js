/**
 * The words and shapes lane 7's pages share (#733): the board, a thread, and
 * the Talk tabs on a session and an article are one design, not three
 * (WIKI-4's "design one thread UI, not two"), so what a row or a post says is
 * decided here once.
 */

import { MINUTE, dayText, plural } from "../../utils/when.js";

/* ── A thread's kind and state ────────────────────────────────────────────── */

/**
 * The chip on the front of a row or a thread: always a word as well as a
 * colour (the drawing's `typeChip`, `shared/talk.js`).
 */
export function typeChip(thread) {
  const { kind, state } = thread;
  if (kind === "question") {
    return state === "answered"
      ? { label: "Answered", kind: "on", icon: "good" }
      : { label: "Question", kind: "warn", icon: "maybe" };
  }
  if (kind === "rumour") {
    if (state === "confirmed") return { label: "Rumour · confirmed", kind: "on", icon: "good" };
    if (state === "denied") return { label: "Rumour · denied", kind: "default", icon: "no" };
    return { label: "Rumour", kind: "warn", icon: "lore" };
  }
  return { label: "Discussion", kind: "default", icon: "discussions" };
}

/** The board's filters (CAMP-19), each a query the server answers. */
export const FILTERS = [
  { id: "all", label: "All", query: {} },
  { id: "questions", label: "Open questions", query: { kind: "question", state: "open" } },
  { id: "rumours", label: "Rumours", query: { kind: "rumour" } },
  { id: "discussions", label: "Discussions", query: { kind: "discussion" } },
];

/**
 * Which filter an address is. A Needs you row sends a GM to the rumours still
 * to decide (`?kind=rumour&state=open`): that is the Rumours filter, narrowed,
 * and the chip says Rumours rather than nothing.
 */
export function filterOf(search) {
  const q = new URLSearchParams(search);
  const kind = q.get("kind");
  if (kind === "question") return "questions";
  if (kind === "rumour") return "rumours";
  if (kind === "discussion") return "discussions";
  return "all";
}

/** The server's query for an address: its `kind` and `state`, and nothing else. */
export function queryOf(search) {
  const q = new URLSearchParams(search);
  const out = {};
  const kind = q.get("kind");
  const state = q.get("state");
  if (["question", "discussion", "rumour"].includes(kind)) out.kind = kind;
  if (["open", "answered", "confirmed", "denied"].includes(state)) out.state = state;
  return out;
}

/* ── What a thread is about ───────────────────────────────────────────────── */

export const ABOUT_ICON = { session: "sessions", wiki: "wiki", quest: "quests" };

/**
 * Where "on <thing>" goes. A quest has no page of its own until the wiki lane
 * makes quests articles (T6(a)), so a rumour's goes to the quest log.
 */
export function aboutHref(about, campaignId) {
  if (!about) return null;
  if (about.kind === "session") return `/sessions/${about.id}`;
  if (about.kind === "wiki") return `/campaigns/${campaignId}/wiki/${about.id}`;
  if (about.kind === "quest") return `/campaigns/${campaignId}/manage`;
  return null;
}

export const threadHref = (campaignId, threadId) => `/campaigns/${campaignId}/discussions/${threadId}`;
export const boardHref = (campaignId) => `/campaigns/${campaignId}/discussions`;

/**
 * The new-thread form's address, carrying what it is about when it was
 * started from a Talk tab ("Start a thread about this").
 */
export function newThreadHref(campaignId, about) {
  const base = `/campaigns/${campaignId}/discussions/new`;
  if (!about) return base;
  return `${base}?${about.kind === "session" ? "session" : "article"}=${about.id}`;
}

/* ── People ───────────────────────────────────────────────────────────────── */

/** A post's writer, by name, or the tombstone's (#654: "Deleted user"). */
export const authorName = (author) => author?.name ?? "Deleted user";

/** "she/her · plays Ossian Vale", or "runs the table" for a GM (#653). */
export function authorMeta(author) {
  if (!author) return null;
  const role = author.is_gm
    ? "runs the table"
    : author.character?.name
      ? `plays ${author.character.name}`
      : null;
  return [author.pronouns, role].filter(Boolean).join(" · ") || null;
}

/**
 * Who the picker can choose, and who the GMs are, from the campaign's member
 * list (`GET /api/campaigns/{id}/members`).
 *
 * The party is the players with an active character, and everyone else among
 * them is named in "The party"'s sentence ("Here that is everyone but
 * Priya"). A GM is never in that list: not having a character is what a GM
 * is, not an exception to the party, and naming one there would be naming a
 * GM in an audience sentence (T10(b), D174).
 */
export function rosterFromMembers(members, meId) {
  const list = members ?? [];
  // The whole name, as the server says it in every audience it reads back —
  // a pill must not change its words between the form and the thread.
  const person = (m) => ({ user_id: m.user_id, name: m.display_name });
  const active = (m) => (m.characters ?? []).find((c) => c.is_active) ?? null;
  const gms = list.filter((m) => m.role === "gm").map(person);
  const players = list
    .filter((m) => m.role !== "gm")
    .map((m) => {
      const c = active(m);
      return { ...person(m), character: c ? { character_id: c.id, name: c.name } : null };
    });
  const characters = list
    .filter((m) => m.role !== "gm")
    .flatMap((m) => {
      const c = active(m);
      return c ? [{ character_id: c.id, name: c.name, played_by: person(m) }] : [];
    });
  const outsideParty = list.filter((m) => m.role !== "gm" && !active(m)).map((m) => m.display_name);
  const meRow = list.find((m) => m.user_id === meId);
  return {
    me: meRow ? person(meRow) : meId ? { user_id: meId, name: "You" } : null,
    total: list.length,
    gms,
    players,
    characters,
    outsideParty,
  };
}

/** "Dana" from "Dana Whitlock": the name the product calls somebody by. */
export const firstName = (name) => (name ?? "").split(" ")[0] || name || "";

/**
 * The audience a new thread starts at: the narrowest a player can choose —
 * just them and the GMs — and the table for a GM (CAMP-19 warns this is the
 * one that is easy to invert).
 */
export function defaultAudience(roster, isGm) {
  const gms = roster?.gms ?? [];
  if (isGm) return { kind: "table", people: [], by: "players", gms };
  return { kind: "mine", user: roster?.me ?? null, people: [], by: "players", gms };
}

/* ── When ─────────────────────────────────────────────────────────────────── */

/**
 * "20 minutes ago", "3 hours ago", "yesterday", "Monday", "8 Sep" — how a
 * forum says when (the drawing's posts and rows). A minute old is "just now".
 */
export function agoText(iso, now = Date.now()) {
  if (!iso) return "";
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return "";
  const age = now - t;
  if (age < MINUTE) return "just now";
  const minutes = Math.floor(age / MINUTE);
  if (minutes < 60) return `${plural(minutes, "minute")} ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 12) return `${plural(hours, "hour")} ago`;
  const day = new Date(t);
  const today = new Date(now);
  if (day.toDateString() === today.toDateString()) return "today";
  const yesterday = new Date(now - 24 * 60 * MINUTE);
  if (day.toDateString() === yesterday.toDateString()) return "yesterday";
  return dayText(iso, now);
}

/** "18 September" — the day a thread was locked, as the drawing says it. */
export const longDay = (iso) =>
  iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long" }) : "";

export const replies = (n) => `${n} ${n === 1 ? "reply" : "replies"}`;
