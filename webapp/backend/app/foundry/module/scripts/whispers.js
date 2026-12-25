// GM whispers in Foundry's chat (D342). No Foundry globals: the chat, the
// timers and the GM list are injected. Contract: docs/design/foundry-push.md,
// "Whispers". Whispers go to GM users only, are sent only by the browser that
// holds the link, and never for routine reconnects or handoffs.

export const DOWN_AFTER_MS = 5 * 60_000;
export const BACKLOG_AFTER_MS = 60_000;
export const BATCH_WINDOW_MS = 1500;

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const escapeHtml = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ESC[c]);

/**
 * deps:
 *   setTimeout, clearTimeout
 *   isHolder()        true while this browser holds the link
 *   gmIds()           ids of the GM users (game.users.filter(u => u.isGM))
 *   gmPresent()       true while a GM is in the world
 *   createMessage({ content, whisper })    ChatMessage.create
 *   t(key, data)      localise and format
 *   log               { debug }
 */
export function createWhispers(deps) {
  const { setTimeout, clearTimeout, isHolder, gmIds, gmPresent, createMessage, t, log } = deps;
  let downTimer = null;
  let downSent = false;
  let pendingPaired = null;
  let batch = [];
  let batchTimer = null;

  async function whisper(key, data = {}, { force = false } = {}) {
    if (!force && !isHolder()) return;
    const to = gmIds();
    if (!Array.isArray(to) || to.length === 0) return; // never fall back to everyone
    const safe = {};
    for (const [k, v] of Object.entries(data)) safe[k] = escapeHtml(v);
    try {
      // Flagged, so the play record never mistakes a notice for table talk.
      await createMessage({ content: t(`QUESTBOARD.Whisper.${key}`, safe), whisper: [...to], flags: { "quest-board": { notice: true } } });
    } catch {
      log.debug("quest-board | whisper failed");
    }
  }

  function clearDown() {
    clearTimeout(downTimer);
    downTimer = null;
  }

  function failed(r) {
    if (r.revoke) return "NotTakenBack";
    if (r.kind === "view_scene") return "NotShown";
    return r.kind === "set_play" || String(r.kind).startsWith("update_") ? "NotUpdated" : "Failed";
  }

  function individual(r) {
    if (!r.ok) return whisper(failed(r), { name: r.name, error: r.error });
    // Sent again after its answer was lost: the first one said so (#1776).
    if (r.duplicate) return undefined;
    // A hero point reset is routine: no whisper.
    if (r.kind === "set_play") return undefined;
    // Showing a map to the GM is silent too (D20).
    if (r.kind === "view_scene") return undefined;
    // A character made from Wayside Table is the GM's until someone gives its
    // player Owner (the module never writes ownership): say so.
    if (r.kind === "create_character") return whisper("CharacterArrived", { name: r.name });
    if (r.revoke) return whisper("TakenBack", { name: r.name });
    // An update makes the document when Foundry no longer has it, and a handout
    // shown again is an update: what was done says which.
    const added = typeof r.created === "boolean" ? r.created : !String(r.kind).startsWith("update_");
    return whisper(added ? "Arrived" : "Updated", { name: r.name });
  }

  function flush() {
    batchTimer = null;
    const items = batch;
    batch = [];
    const old = items.filter((r) => r.ok && r.waitedMs > BACKLOG_AFTER_MS);
    if (old.length > 1) {
      whisper("Backlog", { count: old.length });
      for (const r of items) if (!old.includes(r)) individual(r);
    } else {
      for (const r of items) individual(r);
    }
  }

  return {
    /** A command was applied (or refused). waitedMs is how long it waited, if known. */
    result({ kind, name, ok, error, waitedMs = 0, revoke = false, duplicate = false, created }) {
      batch.push({ kind, name, ok, error, waitedMs, revoke, duplicate, created });
      if (batchTimer === null) batchTimer = setTimeout(flush, BATCH_WINDOW_MS);
    },
    /** A `paired` frame arrived; the whisper goes out once this browser is the holder. */
    paired(campaign) { pendingPaired = campaign || ""; },
    /** A holder or standby frame. Either one means the link is back, so the down timer resets. */
    holderChanged(holder) {
      clearDown();
      downSent = false;
      if (holder && pendingPaired !== null) {
        const campaign = pendingPaired;
        pendingPaired = null;
        whisper("Paired", { campaign });
      } else if (!holder) {
        pendingPaired = null;
      }
    },
    /** The socket dropped while this browser held the link. A routine reconnect says nothing. */
    lost() {
      clearDown();
      if (downSent) return;
      downTimer = setTimeout(() => {
        downTimer = null;
        downSent = true;
        if (gmPresent()) whisper("Down", { minutes: DOWN_AFTER_MS / 60_000 }, { force: true });
      }, DOWN_AFTER_MS);
    },
    /** The link was stopped, forgotten or refused for good. */
    stopped() {
      clearDown();
      pendingPaired = null;
    },
    /** Close code 4401. Only the holder says so. */
    unpaired(wasHolder) {
      clearDown();
      pendingPaired = null;
      if (wasHolder) whisper("Unpaired", {}, { force: true });
    },
  };
}
