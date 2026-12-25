// The Wayside Table connection state machine. No Foundry globals in here: the
// browser pieces (WebSocket, timers, clock, settings) are passed in, so the
// tests can drive every path with fakes. See docs/design/foundry-connection.md,
// "The socket".

export const BACKOFF_SECONDS = [1, 2, 4, 8, 16, 30];
export const STABLE_AFTER_MS = 60_000;
/** How long a refused code is on the form before the old link opens again. */
export const BAD_CODE_SHOWN_MS = 8_000;
export const GM_ROLE = 4;

// Link states. The indicator shows connected / waiting / not_connected; the
// form shows the same word plus the reason for it.
export const State = Object.freeze({
  NOT_CONNECTED: "not_connected",
  CONNECTING: "connecting",
  CONNECTED: "connected",
  WAITING: "waiting",
});

/** "abcdefgh" or "ABCD-EFGH" becomes "ABCD-EFGH". Anything else is null. */
export function normaliseCode(raw) {
  const letters = String(raw ?? "").replace(/[\s-]/g, "").toUpperCase();
  if (!/^[A-Z0-9]{8}$/.test(letters)) return null;
  return `${letters.slice(0, 4)}-${letters.slice(4)}`;
}

/**
 * deps:
 *   WebSocket, setTimeout, clearTimeout, now   injected for tests
 *   url, moduleVersion
 *   isGM()              any GM may hold a link (game.user.isGM)
 *   role()              the user's role number; pairing needs 4
 *   identity()          { world: {...}, user: {...} }, read fresh on each connect
 *   getToken(), setToken(t)       setToken("") clears it
 *   setCampaign(name)             "" clears it
 *   onChange(state)               state: { status, heldBy, message, messageKey }
 *   log                           { debug }: never given a token or a frame
 *   hooks (all optional; slice 2, push):
 *     onCommand(frame)            a command frame arrived while this browser is the holder
 *     onRequest(frame)            a request frame (slice 3, members) arrived while the holder
 *     onPing(serverMs)            a ping arrived, with the server's clock in ms (or undefined)
 *     onPaired(campaignName)      a `paired` frame arrived
 *     onHolder(isHolder)          a holder (true) or standby (false) frame arrived
 *     onLost()                    the socket dropped while this browser was the holder
 *     onStopped()                 stop, forget, or a refusal that will not retry
 *     onUnpaired(wasHolder)       close code 4401
 */
export function createLink(deps) {
  const {
    WebSocket, setTimeout, clearTimeout, now, url, moduleVersion,
    isGM, role, identity, getToken, setToken, setCampaign, onChange, log,
  } = deps;
  const hook = (name, ...args) => { try { deps[name]?.(...args); } catch { log.debug(`quest-board | hook ${name} failed`); } };

  let socket = null;
  let retryTimer = null;
  let attempt = 0;
  let openedAt = null;
  let holder = false;
  let pairing = false; // the open socket was opened with a typed code
  let serverError = null; // the last error frame's message, shown as sent
  let state = { status: State.NOT_CONNECTED, heldBy: null, message: "", messageKey: "" };

  function update(status, extra = {}) {
    state = { status, heldBy: null, message: "", messageKey: "", ...extra };
    onChange({ ...state });
  }

  function send(frame) {
    if (socket && socket.readyState === 1) socket.send(JSON.stringify(frame));
  }

  // The state the holder flag is in while a socket is being dropped on purpose.
  function dropHolder() { holder = false; }

  function detach() {
    clearTimeout(retryTimer);
    retryTimer = null;
    dropHolder();
    if (socket) {
      const old = socket;
      socket = null;
      old.onopen = old.onmessage = old.onerror = old.onclose = null;
      try { old.close(); } catch { /* already closed */ }
    }
  }

  function open(first, forCode = false) {
    detach();
    serverError = null;
    pairing = forCode;
    update(State.CONNECTING);
    let ws;
    try {
      ws = new WebSocket(url);
    } catch {
      // The browser refuses the address itself: a page on https may not open a
      // plain connection. Trying again would be refused the same way (#1776).
      log.debug("quest-board | the browser refused the address");
      hook("onStopped");
      update(State.NOT_CONNECTED, { messageKey: "refused" });
      return;
    }
    socket = ws;
    ws.onopen = () => {
      openedAt = now();
      const { world, user } = identity();
      send({ ...first(), world, user, module_version: moduleVersion });
    };
    ws.onmessage = (ev) => onFrame(ws, ev.data);
    ws.onerror = () => log.debug("quest-board | socket error");
    ws.onclose = (ev) => onClose(ws, ev.code);
  }

  function onFrame(ws, data) {
    if (ws !== socket) return;
    let frame;
    try { frame = JSON.parse(data); } catch { return; }
    if (!frame || typeof frame.type !== "string") return;
    switch (frame.type) {
      case "paired":
        if (typeof frame.token === "string" && frame.token) {
          pairing = false;
          setToken(frame.token);
          setCampaign(frame.campaign?.name ?? "");
          hook("onPaired", frame.campaign?.name ?? "");
        }
        break;
      case "holder":
        holder = true;
        update(State.CONNECTED);
        hook("onHolder", true);
        break;
      case "standby":
        holder = false;
        update(State.WAITING, { heldBy: frame.held_by ?? null });
        hook("onHolder", false);
        break;
      case "ping":
        // The server's clock rides along (ms) so the play record can place
        // events that were buffered while the socket was down.
        hook("onPing", frame.t);
        send({ type: "pong" });
        break;
      case "error":
        serverError = typeof frame.message === "string" ? frame.message : null;
        break;
      case "command":
        // Only the holder applies commands. Never log the content.
        if (!holder) {
          log.debug("quest-board | ignoring command while on standby");
          break;
        }
        hook("onCommand", frame);
        break;
      case "request":
        // A question for the holder only (docs/design/foundry-members.md).
        if (!holder) {
          log.debug("quest-board | ignoring request while on standby");
          break;
        }
        hook("onRequest", frame);
        break;
      default:
        log.debug("quest-board | ignoring unknown frame type");
    }
  }

  function onClose(ws, code) {
    if (ws !== socket) return;
    socket = null;
    const wasHolder = holder;
    holder = false;
    if (openedAt !== null && now() - openedAt >= STABLE_AFTER_MS) attempt = 0;
    openedAt = null;
    const why = serverError ? { message: serverError } : null;
    const mistyped = pairing && Boolean(getToken());
    pairing = false;
    if (code === 4401 && mistyped) {
      // The code was refused, not the pairing this browser already has: say
      // so, and go back to it (#1776).
      update(State.NOT_CONNECTED, why ?? { messageKey: "badCode" });
      retryTimer = setTimeout(() => { retryTimer = null; connect(); }, BAD_CODE_SHOWN_MS);
      return;
    }
    if (code === 4401) {
      setToken("");
      setCampaign("");
      hook("onUnpaired", wasHolder);
      update(State.NOT_CONNECTED, why ?? { messageKey: "unpaired" });
      return;
    }
    if (code === 4403 || code === 4409) {
      hook("onStopped");
      update(State.NOT_CONNECTED, why ?? { messageKey: code === 4403 ? "notGm" : "otherWorld" });
      return;
    }
    if (!getToken()) {
      hook("onStopped");
      // A pair attempt that dropped before it was answered: the code is spent.
      update(State.NOT_CONNECTED, why ?? {});
      return;
    }
    if (wasHolder) hook("onLost");
    const delay = BACKOFF_SECONDS[Math.min(attempt, BACKOFF_SECONDS.length - 1)] * 1000;
    attempt += 1;
    update(State.NOT_CONNECTED, { messageKey: "reconnecting" });
    retryTimer = setTimeout(() => { retryTimer = null; connect(); }, delay);
  }

  function connect() {
    if (!isGM()) return;
    const token = getToken();
    if (!token) {
      // Never paired (or already forgotten): the form says "not paired yet".
      // The "unpaired" message is for a token the server rejected (4401).
      update(State.NOT_CONNECTED);
      return;
    }
    open(() => ({ type: "hello", token }));
  }

  return {
    get state() { return { ...state }; },
    get isHolder() { return holder; },
    /** Send a frame (a result or an event) if the socket is open. */
    send,
    /** Open the link if there is a token. Does nothing at all for a non-GM. */
    start() {
      if (!isGM()) return;
      attempt = 0;
      connect();
    },
    /** Pair with a typed code. Returns false (and opens nothing) if it can't. */
    pair(rawCode) {
      if (!isGM()) return false;
      if (role() !== GM_ROLE) {
        update(State.NOT_CONNECTED, { messageKey: "notGm" });
        return false;
      }
      const code = normaliseCode(rawCode);
      if (!code) {
        update(State.NOT_CONNECTED, { messageKey: "badCodeShape" });
        return false;
      }
      attempt = 0;
      open(() => ({ type: "pair", code }), true); // the code lives in this closure only
      return true;
    },
    /** Clear this user's pairing and close the socket. */
    forget() {
      detach();
      setToken("");
      setCampaign("");
      hook("onStopped");
      update(State.NOT_CONNECTED, { messageKey: "forgotten" });
    },
    stop() {
      detach();
      hook("onStopped");
      update(State.NOT_CONNECTED);
    },
  };
}
