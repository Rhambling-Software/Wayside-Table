// The Quest Board connection state machine. No Foundry globals in here: the
// browser pieces (WebSocket, timers, clock, settings) are passed in, so the
// tests can drive every path with fakes. See docs/design/foundry-connection.md,
// "The socket".

export const BACKOFF_SECONDS = [1, 2, 4, 8, 16, 30];
export const STABLE_AFTER_MS = 60_000;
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
 */
export function createLink(deps) {
  const {
    WebSocket, setTimeout, clearTimeout, now, url, moduleVersion,
    isGM, role, identity, getToken, setToken, setCampaign, onChange, log,
  } = deps;

  let socket = null;
  let retryTimer = null;
  let attempt = 0;
  let openedAt = null;
  let serverError = null; // the last error frame's message, shown as sent
  let state = { status: State.NOT_CONNECTED, heldBy: null, message: "", messageKey: "" };

  function update(status, extra = {}) {
    state = { status, heldBy: null, message: "", messageKey: "", ...extra };
    onChange({ ...state });
  }

  function send(frame) {
    if (socket && socket.readyState === 1) socket.send(JSON.stringify(frame));
  }

  function detach() {
    clearTimeout(retryTimer);
    retryTimer = null;
    if (socket) {
      const old = socket;
      socket = null;
      old.onopen = old.onmessage = old.onerror = old.onclose = null;
      try { old.close(); } catch { /* already closed */ }
    }
  }

  function open(first) {
    detach();
    serverError = null;
    update(State.CONNECTING);
    const ws = new WebSocket(url);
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
          setToken(frame.token);
          setCampaign(frame.campaign?.name ?? "");
        }
        break;
      case "holder":
        update(State.CONNECTED);
        break;
      case "standby":
        update(State.WAITING, { heldBy: frame.held_by ?? null });
        break;
      case "ping":
        send({ type: "pong" });
        break;
      case "error":
        serverError = typeof frame.message === "string" ? frame.message : null;
        break;
      case "command":
        // Reserved for a later slice. Log the type only, never the content.
        log.debug("quest-board | ignoring frame: command");
        break;
      default:
        log.debug("quest-board | ignoring unknown frame type");
    }
  }

  function onClose(ws, code) {
    if (ws !== socket) return;
    socket = null;
    if (openedAt !== null && now() - openedAt >= STABLE_AFTER_MS) attempt = 0;
    openedAt = null;
    const why = serverError ? { message: serverError } : null;
    if (code === 4401) {
      setToken("");
      setCampaign("");
      update(State.NOT_CONNECTED, why ?? { messageKey: "unpaired" });
      return;
    }
    if (code === 4403 || code === 4409) {
      update(State.NOT_CONNECTED, why ?? { messageKey: code === 4403 ? "notGm" : "otherWorld" });
      return;
    }
    if (!getToken()) {
      // A pair attempt that dropped before it was answered: the code is spent.
      update(State.NOT_CONNECTED, why ?? {});
      return;
    }
    const delay = BACKOFF_SECONDS[Math.min(attempt, BACKOFF_SECONDS.length - 1)] * 1000;
    attempt += 1;
    update(State.NOT_CONNECTED, { messageKey: "reconnecting" });
    retryTimer = setTimeout(() => { retryTimer = null; connect(); }, delay);
  }

  function connect() {
    if (!isGM()) return;
    const token = getToken();
    if (!token) {
      update(State.NOT_CONNECTED, { messageKey: "unpaired" });
      return;
    }
    open(() => ({ type: "hello", token }));
  }

  return {
    get state() { return { ...state }; },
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
      open(() => ({ type: "pair", code })); // the code lives in this closure only
      return true;
    },
    /** Clear this user's pairing and close the socket. */
    forget() {
      detach();
      setToken("");
      setCampaign("");
      update(State.NOT_CONNECTED, { messageKey: "forgotten" });
    },
    stop() {
      detach();
      update(State.NOT_CONNECTED);
    },
  };
}
