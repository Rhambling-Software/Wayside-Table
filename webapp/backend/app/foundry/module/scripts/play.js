// The play record: what happens in the world while a session is played, sent to
// Wayside Table in batches (#1382). Contract: docs/design/foundry-play-record.md,
// "The socket". No Foundry globals in here: the world is reached through
// injected functions, so the tests drive every path with fakes.
//
// The module captures only between the server's `events` and `events_off`
// requests, reads only the chat paths the server sent (after checking their
// shape), and never logs a name, a roll or a line of chat.

import { PATH_RE, KEY_RE, cleanValue, userId } from "./members.js";
import { publicHtml } from "./publicText.js";

export const MAX_FIELDS = 20;
export const BATCH_SIZE = 20;
export const BUFFER_MAX = 200;
export const SEND_INTERVAL_MS = 1000;
export const TEXT_MAX = 300;
export const LABEL_MAX = 100;
export const NAME_MAX = 100;
export const ROLLS_MAX = 10;
export const D20_MAX = 10;
// After becoming the holder, a buffer nobody asked for is thrown away.
export const STALE_AFTER_MS = 2000;
// A flood of bookmarks must not push real events out of the buffer or the record.
export const BOOKMARK_GAP_MS = 5000;
export const BOOKMARKS_BUFFERED_MAX = 20;

const UUID_RE = /^(Actor|Scene)\.[A-Za-z0-9.]{1,200}$/;

/** Plain text from a string that may hold HTML: what the players can't see and
 *  the tags gone, spaces collapsed, cut. */
export function plainText(value, limit = TEXT_MAX) {
  if (typeof value !== "string") return "";
  return publicHtml(value).replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim().slice(0, limit);
}

/** The request's chat fields if every one passes the shape check, else null.
 *  An empty list is fine: a system with no adapter reads no paths. */
export function checkChatFields(fields) {
  if (!Array.isArray(fields) || fields.length > MAX_FIELDS) return null;
  const out = [];
  for (const f of fields) {
    if (!f || typeof f.key !== "string" || typeof f.path !== "string") return null;
    if (!KEY_RE.test(f.key) || !PATH_RE.test(f.path)) return null;
    out.push({ key: f.key, path: f.path });
  }
  return out;
}

const ACTOR_ID_RE = /^[A-Za-z0-9]{1,64}$/;

/** A Foundry document id as a plain string, or undefined. */
export function actorId(value) {
  return typeof value === "string" && ACTOR_ID_RE.test(value) ? value : undefined;
}

export const WHISPER_IDS_MAX = 20;

/** The plain user ids a whisper went to (at most 20), or undefined when none. */
export function whisperIds(value) {
  if (!Array.isArray(value)) return undefined;
  const out = [];
  for (const v of value) {
    const id = userId(v);
    if (id && !out.includes(id) && out.length < WHISPER_IDS_MAX) out.push(id);
  }
  return out.length > 0 ? out : undefined;
}

function d20Results(roll) {
  const out = [];
  for (const term of roll?.dice ?? []) {
    if (term?.faces !== 20) continue;
    for (const r of term.results ?? []) {
      if (r?.active === false) continue;
      if (typeof r?.result === "number" && Number.isFinite(r.result) && out.length < D20_MAX) out.push(r.result);
    }
  }
  return out;
}

/**
 * deps:
 *   now()                 ms since epoch
 *   setTimeout, clearTimeout
 *   canSend()             true while this browser holds the link and the socket is open
 *   send(frame)           send a frame on the link
 *   emit(payload)         the module's socket channel to the other clients
 *   getProperty(doc, path)  foundry.utils.getProperty
 *   nameOf(uuid)          the name of the document a UUID points at, or null
 *   nameSeen(uuid)        true only when the players can see that name in
 *                         Foundry (a visible token whose name is shown); a
 *                         name they can't see is hidden in the event's public
 *                         form (D366), the event itself stays public
 *   unseenNames()         optional: names of creatures on the scene the players
 *                         can't see (a hidden token, a name not shown, an
 *                         actor behind a renamed token); one also shown, or a
 *                         player's character, is left out
 *   userName(id)          a Foundry user's name, or null
 *   currentUser()         { id, name, isGM }
 *   isGM(userId)          whether a Foundry user is a GM (marks each bookmark `by_gm`,
 *                         and only a GM's browser can say whether capture is on)
 *   gmPresent()           optional: whether any GM is in the world now
 *   randomId()            a fresh id for a bookmark
 *   onCapture(on)         optional: capture started or stopped (the holder's, near or far)
 *   log                   { debug }: never given a name, a roll or a line of chat
 */
export function createPlay(deps) {
  const {
    now, setTimeout, clearTimeout, canSend, send, emit,
    getProperty, nameOf, nameSeen, userName, currentUser, randomId, log,
  } = deps;
  const isGM = (id) => { try { return deps.isGM?.(id) === true; } catch { return false; } };

  const gmPresent = () => { try { return deps.gmPresent?.() !== false; } catch { return false; } };

  /** The unseen names that appear, as whole words in any case, in *text*: the
   *  server replaces them in the public form (D366). At most 20. */
  function hiddenWordsIn(text) {
    if (!text) return [];
    let names = [];
    try { names = deps.unseenNames?.() ?? []; } catch { return []; }
    if (!Array.isArray(names)) return [];
    const lower = text.toLowerCase();
    const out = [];
    for (const n of names) {
      if (typeof n !== "string") continue;
      const name = n.trim().slice(0, NAME_MAX);
      if (name.length < 2 || !lower.includes(name.toLowerCase())) continue;
      const esc = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      if (!new RegExp(`(?<![\\p{L}\\p{N}_])${esc}(?![\\p{L}\\p{N}_])`, "iu").test(text)) continue;
      if (!out.some((o) => o.toLowerCase() === name.toLowerCase())) out.push(name);
      if (out.length >= 20) break;
    }
    return out;
  }

  let enabled = false;
  // Whether the holder, in another browser, is capturing (told over the socket
  // channel). Only a hint for whether to show the "Mark this moment" button.
  let remoteOn = false;
  let shown = false;

  /** Tell this browser's UI whether the button should show, when that changes. */
  function announceCapturing() {
    const now_ = enabled || remoteOn;
    if (now_ === shown) return;
    shown = now_;
    try { deps.onCapture?.(shown); } catch { /* a UI hook must not stop capture */ }
  }

  // True from taking the link until the server says whether to capture. The
  // other clients may still believe what the last holder told them.
  let undecided = false;

  /** Capture on or off. The holder tells the other clients when it changes. */
  function setEnabled(value) {
    if (value === enabled && !undecided) return;
    enabled = value;
    undecided = false;
    remoteOn = false; // this browser holds the link: nobody else is capturing
    try { emit({ type: "capture", on: value }); } catch { /* the channel is only a hint */ }
    announceCapturing();
  }
  function ask() {
    try { emit({ type: "capture?" }); } catch { /* nobody to ask */ }
  }
  let fields = [];
  let offset = null; // server clock minus ours, ms, from the last ping
  let buffer = [];
  let timer = null;
  let staleTimer = null;
  let lastSent = -Infinity;
  const lastBookmark = new Map(); // sender id -> when their last bookmark was taken

  /**
   * Who may mark a moment: anyone at the table (D361, Q269 (a)). The limits
   * below stay: 5 seconds per person, and the buffer cap. The server keeps 15
   * per person and 60 per session.
   */
  function mayBookmark(/* senderId */) { return true; }

  /** Rate limit and buffer cap for a bookmark; true if it may go in. */
  function admitBookmark(senderId) {
    if (!mayBookmark(senderId)) return false;
    const key = String(senderId);
    const last = lastBookmark.get(key);
    if (last !== undefined && now() - last < BOOKMARK_GAP_MS) return false;
    const held = buffer.reduce((n, e) => n + (e.kind_hint === "bookmark" ? 1 : 0), 0);
    // Full of bookmarks, or no room: drop the new one, never a real event.
    if (held >= BOOKMARKS_BUFFERED_MAX || buffer.length >= BUFFER_MAX) return false;
    lastBookmark.set(key, now());
    if (lastBookmark.size > 200) lastBookmark.delete(lastBookmark.keys().next().value);
    return true;
  }

  function frame(events) {
    const data = { events };
    if (offset !== null) data.offset_ms = offset;
    return { type: "event", name: "play", data };
  }

  function flush() {
    timer = null;
    if (buffer.length === 0 || !canSend()) return;
    const events = buffer.splice(0, BATCH_SIZE);
    lastSent = now();
    send(frame(events));
    schedule();
  }

  function schedule() {
    if (timer !== null || buffer.length === 0 || !canSend()) return;
    const wait = Math.max(0, SEND_INTERVAL_MS - (now() - lastSent));
    timer = setTimeout(flush, wait);
  }

  function push(event) {
    if (!enabled) return;
    buffer.push(event);
    // Past the cap the oldest go first.
    while (buffer.length > BUFFER_MAX) buffer.shift();
    schedule();
  }

  function drop() {
    buffer = [];
    clearTimeout(timer);
    timer = null;
  }

  function stopStale() {
    clearTimeout(staleTimer);
    staleTimer = null;
  }

  /** True when a UUID the adapter asked for is the speaking actor or its token. */
  function isSpeaker(uuid, speaker) {
    const parts = uuid.split(".");
    const token = actorId(speaker?.token);
    const actor = actorId(speaker?.actor);
    const t = parts.indexOf("Token");
    // A token's UUID: the same token only. Two unlinked tokens of one actor
    // share the actor's id, so the actor id decides nothing here.
    if (t >= 0) return token !== undefined && parts[t + 1] === token;
    return actor !== undefined && parts.length === 2 && parts[0] === "Actor" && parts[1] === actor;
  }

  /** Whether the players can see a UUID's name; a failure counts as not seen. */
  function seenBy(uuid) {
    try { return typeof nameSeen === "function" && nameSeen(uuid) === true; } catch { return false; }
  }

  /** Whether the players can see the speaker's name: the token when the
   *  message names one on a scene, else the actor. A speaker with neither (a
   *  user typing as themselves) has no creature name to hide. */
  function speakerSeen(speaker) {
    const token = actorId(speaker?.token);
    const scene = actorId(speaker?.scene);
    const actor = actorId(speaker?.actor);
    if (token && scene) return seenBy(`Scene.${scene}.Token.${token}`);
    if (actor) return seenBy(`Actor.${actor}`);
    return true;
  }

  /** The requested values, and the keys whose name the players can't see. */
  function read(message) {
    const values = {};
    const hiddenNames = [];
    for (const { key, path } of fields) {
      let v;
      try { v = getProperty(message, path); } catch { continue; }
      if (v === undefined) continue;
      // A UUID is never sent: it becomes the name it points at, or nothing.
      if (typeof v === "string" && UUID_RE.test(v)) {
        // The speaker as its own target (pf2e names the roller on a save):
        // dropped before anything is asked of it, so it neither names nor
        // hides the event.
        if (isSpeaker(v, message.speaker)) continue;
        let name = null;
        try { name = nameOf(v); } catch { /* unresolved */ }
        if (typeof name !== "string" || !name) continue;
        // A hidden token, or one whose name the players can't see (a pf2e
        // creature they haven't identified): the name is hidden in the public
        // form, the event stays (D366).
        if (!seenBy(v)) hiddenNames.push(key);
        v = name;
      }
      // A path to an object (pf2e's `appliedDamage`) says only that it is
      // there: the adapter reads it as a marker, and none of it is sent.
      if (v !== null && typeof v === "object" && !Array.isArray(v)) v = true;
      const c = cleanValue(v);
      if (c.keep) values[key] = c.value;
    }
    return { values, hiddenNames };
  }

  function chatEvent(message) {
    if (!message || typeof message.id !== "string" || !message.id) return null;
    // Our own whispers (the connection's notices) are not play.
    if (message.flags?.["quest-board"]) return null;
    const rolls = [];
    for (const r of (message.rolls ?? []).slice(0, ROLLS_MAX)) {
      if (typeof r?.total !== "number" || !Number.isFinite(r.total)) continue;
      rolls.push({ formula: String(r.formula ?? "").slice(0, 100), total: r.total, d20: d20Results(r) });
    }
    const flavor = plainText(message.flavor);
    const text = rolls.length === 0 ? plainText(message.content) : "";
    const { values, hiddenNames } = read(message);
    const actor = plainText(message.speaker?.alias, NAME_MAX) || undefined;
    if (actor && !speakerSeen(message.speaker)) hiddenNames.unshift("actor");
    if (rolls.length === 0 && !text && !flavor && Object.keys(values).length === 0) return null;
    const private_ = message.blind === true || (Array.isArray(message.whisper) && message.whisper.length > 0);
    const author = message.author ?? message.user;
    const event = {
      id: `chat:${message.id}`,
      kind_hint: rolls.length > 0 ? "roll" : "chat",
      // When the holder saw it, on the holder's clock: a message's own
      // timestamp is set by whoever created it, and a player's clock (or a
      // player) could put it anywhere in the session.
      at: now(),
      audience: private_ ? "gm" : "public",
      actor,
      // The speaking actor's plain Foundry id (never a UUID), so the server can
      // tie a typed line to a member's linked character, for erasure.
      actor_id: actorId(message.speaker?.actor),
      // Who wrote it, as a plain Foundry user id, and (for a whisper that is
      // not a blind roll) who it went to: the server turns both into members,
      // so a whisper between players reaches exactly those players (D368).
      author_id: userId(author?.id ?? author),
      whisper_ids: message.blind === true ? undefined : whisperIds(message.whisper),
      user: plainText(author?.name ?? userName(author?.id ?? author), NAME_MAX) || undefined,
      flavor,
      text,
      rolls,
      values,
    };
    if (hiddenNames.length > 0) event.hidden_names = hiddenNames;
    // A hidden creature named in what someone typed, or in a roll's flavor.
    const words = hiddenWordsIn([text, flavor].filter(Boolean).join("\n"));
    if (words.length > 0) event.hidden_words = words;
    return event;
  }

  function combatEvent(combat, suffix, hint, extra = {}) {
    if (!combat || typeof combat.id !== "string") return null;
    return { id: `combat:${combat.id}:${suffix}`, kind_hint: hint, at: now(), audience: "public", ...extra };
  }

  function whole(n) { return Number.isInteger(n) && n >= 0 && n <= 9999 ? n : undefined; }

  return {
    get enabled() { return enabled; },
    get buffered() { return buffer.length; },
    get offset() { return offset; },

    /** The server's `events` / `events_off` request. Returns true if it was ours. */
    request(req) {
      if (req?.name === "events") {
        const checked = checkChatFields(req.chat ?? []);
        if (!checked) {
          log.debug("quest-board | events request refused: bad fields");
          setEnabled(false);
          return true;
        }
        stopStale();
        fields = checked;
        setEnabled(true);
        schedule();
        return true;
      }
      if (req?.name === "events_off") {
        // The session ended: one last try for what is waiting, then forget it.
        if (enabled && canSend()) {
          while (buffer.length > 0) send(frame(buffer.splice(0, BATCH_SIZE)));
        }
        setEnabled(false);
        drop();
        return true;
      }
      return false;
    },

    /** The server's ping carried its clock (ms). */
    onPing(serverMs) {
      if (typeof serverMs === "number" && Number.isFinite(serverMs)) offset = Math.round(serverMs - now());
    },

    /** A holder frame (true) or a standby frame (false). */
    onHolder(isHolder) {
      stopStale();
      if (isHolder) {
        // Capturing waits for the server's `events`, which follows straight
        // away while a session is being played. If it does not come, whatever
        // was buffered during an outage belongs to a session that is over, and
        // the other clients are told that capture is off.
        enabled = false;
        undecided = true;
        staleTimer = setTimeout(() => {
          staleTimer = null;
          if (enabled) return;
          setEnabled(false);
          drop();
        }, STALE_AFTER_MS);
      } else {
        // Another browser holds the link, and only that one knows whether
        // capture is on. So this one says nothing, and asks.
        const wasHolding = enabled || undecided;
        enabled = false;
        undecided = false;
        drop();
        if (wasHolding) ask();
        announceCapturing();
      }
    },

    /** The socket dropped: keep capturing, the buffer holds it for the reconnect. */
    onLost() { clearTimeout(timer); timer = null; },

    /** Pairing ended or the link stopped for good. */
    onStopped() { setEnabled(false); drop(); stopStale(); },

    onChat(message) {
      if (!enabled) return;
      let event = null;
      try { event = chatEvent(message); } catch { log.debug("quest-board | a chat message could not be read"); }
      if (event) push(event);
    },

    onCombatStart(combat, update) {
      const e = combatEvent(combat, "start", "combat_start", { round: whole(update?.round ?? combat?.round) });
      if (e) push(e);
    },

    onCombatUpdate(combat, change) {
      if (!enabled || !combat || (combat.round ?? 0) < 1) return;
      const round = whole(combat.round);
      if (change && "round" in change) {
        const e = combatEvent(combat, `r${round}`, "round", { round });
        if (e) push(e);
      }
      if (change && ("turn" in change || "round" in change)) {
        const turn = whole(combat.turn);
        const c = combat.combatant;
        const who = plainText(c?.name, NAME_MAX) || undefined;
        // A hidden combatant's turn is the GM's only. A visible one whose
        // token name the players can't see stays public, with its name hidden
        // in the public form (D366).
        let hiddenTurn = false;
        try { hiddenTurn = c?.hidden === true || c?.token?.hidden === true; } catch { hiddenTurn = true; }
        let nameHidden = false;
        try { nameHidden = c?.token?.playersCanSeeName === false; } catch { nameHidden = true; }
        const extra = { round, turn, actor: who, audience: hiddenTurn ? "gm" : "public" };
        if (nameHidden && who) extra.hidden_names = ["actor"];
        const e = combatEvent(combat, `r${round}t${turn}`, "turn", extra);
        if (e) push(e);
      }
    },

    onCombatDelete(combat) {
      const e = combatEvent(combat, "end", "combat_end", { round: whole(combat?.round) });
      if (e) push(e);
    },

    /**
     * Mark this moment. The holder records it; any other client hands it to
     * the holder over the module's socket channel, which never trusts the
     * sender's own claim of who it is.
     *
     * True when the mark was kept, or handed to a holder that is there to keep
     * it. False when it was refused: too soon after this person's last one, no
     * room, or nobody capturing.
     */
    bookmark(label) {
      const text = plainText(label, LABEL_MAX);
      if (enabled) {
        const me = currentUser();
        if (!admitBookmark(me?.id)) return false;
        push({
          id: `bookmark:${randomId()}`, kind_hint: "bookmark", at: now(), audience: "public",
          user: plainText(me?.name, NAME_MAX) || undefined, text, by_gm: me?.isGM === true,
        });
        return true;
      }
      if (!remoteOn || undecided || !gmPresent()) return false;
      // The holder has the same limit and can't answer, so it is checked here.
      if (!admitBookmark(currentUser()?.id)) return false;
      emit({ type: "bookmark", label: text });
      return true;
    },

    /** True while this user can mark a moment: the holder is capturing. */
    get capturing() { return enabled || remoteOn; },

    /** Ask the holder, if there is one, whether it is capturing. */
    ask,

    /** A payload from the module's socket channel, with the sender's user id. */
    onSocket(payload, senderId) {
      if (payload?.type === "capture") {
        // Only a hint for a button: never trusted for anything else, and the
        // holder's own state is its own.
        if (!isGM(senderId)) return;
        if (!enabled && !undecided && typeof payload.on === "boolean") {
          remoteOn = payload.on;
          announceCapturing();
        }
        return;
      }
      if (payload?.type === "capture?") {
        if (enabled) { try { emit({ type: "capture", on: true }); } catch { /* hint only */ } }
        return;
      }
      if (!enabled || payload?.type !== "bookmark") return;
      const text = plainText(payload.label, LABEL_MAX);
      let who = null;
      try { who = userName(senderId); } catch { /* unknown sender */ }
      if (typeof who !== "string") return;
      if (!admitBookmark(senderId)) return;
      push({
        id: `bookmark:${randomId()}`, kind_hint: "bookmark", at: now(), audience: "public",
        user: plainText(who, NAME_MAX) || undefined, text, by_gm: isGM(senderId),
      });
    },
  };
}
