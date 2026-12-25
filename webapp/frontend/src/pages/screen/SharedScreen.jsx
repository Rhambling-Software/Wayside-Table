/**
 * The shared screen (#1552, TABLE-3; docs/design/shared-screen.md).
 *
 * What a TV or tablet on the table shows. No sign-in, no chrome, no controls:
 * nobody taps a TV, so it has nothing to tap. It makes itself a screen on the
 * server, shows the pairing code the GM types in Table mode, and once paired
 * shows the newest thing the GM showed to it.
 *
 * It keeps its secret in localStorage so a reload stays paired. A 401 means
 * the server no longer knows it (revoked, or the database was reset), so it
 * starts again with a new one. It polls rather than holding a socket open: a
 * TV browser left up for an evening is the least reliable client there is, and
 * a missed poll costs seconds. After 30 seconds of failures it keeps the last
 * thing up and says so.
 */

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createScreen, fetchScreenMe } from "../../api/screens.js";
import { Icon } from "../../ui/index.js";
import "./SharedScreen.css";

export const TOKEN_KEY = "qb.screen.token";
export const UNPAIRED_POLL_MS = 5000;
export const PAIRED_POLL_MS = 3000;
export const LOST_AFTER_MS = 30000;
export const ANSWER_WITHIN_MS = 10000;

function readToken() {
  try {
    return window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}
function writeToken(token) {
  try {
    if (token) window.localStorage.setItem(TOKEN_KEY, token);
    else window.localStorage.removeItem(TOKEN_KEY);
  } catch {
    // Private mode or a locked-down TV browser: the screen works, it just
    // needs pairing again after a reload.
  }
}

/** "K7Q4MX" as "K7Q-4MX". */
export const formatCode = (code) => {
  const c = String(code ?? "")
    .replace(/[^A-Za-z0-9]/g, "")
    .toUpperCase();
  return c.length > 3 ? `${c.slice(0, 3)}-${c.slice(3)}` : c;
};

// The reveal's kind, as the server stores it (`shelf_reveals.kind`), in words.
const KIND_WORDS = { handout: "Handout", stat_block: "Stat block" };

function ListColumn({ title, items }) {
  const list = Array.isArray(items) ? items : [];
  return (
    <div>
      <b>{title}</b>
      {list.length === 0 ? (
        <p className="ss__none">None.</p>
      ) : (
        <ul>
          {list.map((t, i) => (
            <li key={`${i}:${t}`}>{t}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** `ask(signal)`, given up on when no answer comes: a request that hangs after
 * a change of Wi-Fi would otherwise hold up every poll after it (#1733). */
async function answered(ask) {
  const giveUp = new AbortController();
  const t = setTimeout(() => giveUp.abort(), ANSWER_WITHIN_MS);
  try {
    return await ask(giveUp.signal);
  } finally {
    clearTimeout(t);
  }
}

export default function SharedScreen() {
  const [view, setView] = useState(null); // the last good answer
  const [lost, setLost] = useState(false);
  const token = useRef(null);
  const pairedRef = useRef(false);
  const busy = useRef(false);
  const lastGood = useRef(0);
  const timer = useRef(null);
  const alive = useRef(true);

  useEffect(() => {
    document.title = "Wayside Table";
  }, []);

  useEffect(() => {
    alive.current = true;
    token.current = readToken();
    lastGood.current = Date.now();

    const schedule = () => {
      clearTimeout(timer.current);
      if (!alive.current) return;
      timer.current = setTimeout(poll, pairedRef.current ? PAIRED_POLL_MS : UNPAIRED_POLL_MS);
    };

    const make = async () => {
      const made = await answered(createScreen);
      if (!alive.current) return;
      token.current = made.token;
      writeToken(made.token);
      pairedRef.current = false;
      lastGood.current = Date.now();
      setLost(false);
      setView({ paired: false, code: made.code, code_expires_at: made.code_expires_at });
    };

    async function poll() {
      if (busy.current || !alive.current) return;
      busy.current = true;
      try {
        if (!token.current) {
          await make();
        } else {
          try {
            const me = await answered((signal) => fetchScreenMe(token.current, signal));
            if (!alive.current) return;
            pairedRef.current = Boolean(me.paired);
            lastGood.current = Date.now();
            setLost(false);
            setView(me);
          } catch (e) {
            if (e?.status !== 401) throw e;
            token.current = null;
            writeToken(null);
            await make();
          }
        }
      } catch {
        if (alive.current && Date.now() - lastGood.current >= LOST_AFTER_MS) setLost(true);
      } finally {
        busy.current = false;
        schedule();
      }
    }

    const wake = () => {
      if (document.visibilityState === "hidden") return;
      clearTimeout(timer.current);
      poll();
    };
    window.addEventListener("focus", wake);
    document.addEventListener("visibilitychange", wake);
    poll();

    return () => {
      alive.current = false;
      clearTimeout(timer.current);
      window.removeEventListener("focus", wake);
      document.removeEventListener("visibilitychange", wake);
    };
  }, []);

  // Keep the display awake where the browser lets us. The lock is dropped
  // when the tab is hidden, so it is asked for again when it comes back.
  useEffect(() => {
    let lock = null;
    let gone = false;
    const hold = async () => {
      try {
        const next = await navigator.wakeLock?.request?.("screen");
        if (gone) next?.release?.();
        else lock = next ?? null;
      } catch {
        // Refused (battery saver, no permission): the TV's own setting wins.
      }
    };
    const again = () => {
      if (document.visibilityState === "visible") hold();
    };
    hold();
    document.addEventListener("visibilitychange", again);
    return () => {
      gone = true;
      document.removeEventListener("visibilitychange", again);
      lock?.release?.();
    };
  }, []);

  const showing = view?.paired && !view.paused ? view.showing : null;
  // The table is on a break (#1555): instead of whatever was up before it.
  const paused = Boolean(view?.paired && view.paused);
  const lines = view?.paired && !paused ? view.lines : null;
  const turns = view?.paired && !paused ? view.turns : null;
  // A reveal is showing and a fight runs: the turn goes in a strip under it.
  const strip = Boolean(turns) && Boolean(showing) && !lines;
  const code = view && !view.paired ? formatCode(view.code) : "";

  // A long handout is made smaller until it fits: the screen has no controls,
  // so nothing can be scrolled to (rc2 test). Measured straight after each
  // render that changes what's shown, and again when the window resizes.
  const frame = useRef(null);
  const inner = useRef(null);
  const [size, setSize] = useState(0);
  useEffect(() => {
    const again = () => setSize((n) => n + 1);
    window.addEventListener("resize", again);
    return () => window.removeEventListener("resize", again);
  }, []);
  useLayoutEffect(() => {
    const box = frame.current;
    const body = inner.current;
    if (!box || !body) return;
    let fit = 1;
    body.style.setProperty("--fit", "1");
    while (body.scrollHeight > box.clientHeight && fit > 0.35) {
      fit = Math.round((fit - 0.05) * 100) / 100;
      body.style.setProperty("--fit", String(fit));
    }
  }, [showing?.id, showing?.title, showing?.player_text, lost, size, lines, turns, strip, paused]);

  return (
    <main className="ssp" ref={frame}>
      <div
        className={`ss__inner${lost ? " ss__inner--lost" : ""}${strip ? " ss__inner--strip" : ""}${lines ? " ss__inner--left" : ""}`}
        ref={inner}
      >
        {view === null ? (
          <span className="ss__brand">Wayside Table</span>
        ) : !view.paired ? (
          <>
            <span className="ss__brand">Wayside Table</span>
            <p className="ss__lead">Type this on your device to show things here</p>
            <div className="ss__code" role="img" aria-label={`Pairing code ${code.replace("-", "").split("").join(" ")}`}>
              {code}
            </div>
            <p className="ss__small">Table mode → Show on a screen</p>
          </>
        ) : lines ? (
          <>
            <h1 className="ss__kind">This table’s lines and veils</h1>
            <div className="ss__cols">
              <ListColumn title="Lines" items={lines.lines} />
              <ListColumn title="Veils" items={lines.veils} />
            </div>
          </>
        ) : (
          <>
            <p className="ss__where">{[view.campaign_name, view.session_title].filter(Boolean).join(" · ")}</p>
            <div aria-live="polite" className="ss__show">
              {paused ? (
                <>
                  <h1 className="ss__title">Paused for a break</h1>
                  <p className="ss__line">The GM starts the game again when everyone is back.</p>
                </>
              ) : showing ? (
                <>
                  <span className="ss__kind">{KIND_WORDS[showing.kind] ?? "Shown"}</span>
                  <h1 className="ss__title">{showing.title}</h1>
                  {showing.player_text && <p className="ss__line">{showing.player_text}</p>}
                </>
              ) : turns ? (
                <>
                  <span className="ss__kind">Round {turns.round}</span>
                  <h1 className="ss__title">{turns.current ? `${turns.current}’s turn` : "Turns"}</h1>
                  {turns.next?.length > 0 && (
                    <ol className="ss__order" aria-label="Then">
                      {turns.next.map((n, i) => (
                        <li key={`${i}:${n}`}>{n}</li>
                      ))}
                    </ol>
                  )}
                </>
              ) : (
                <p className="ss__line">Nothing shown yet.</p>
              )}
            </div>
          </>
        )}
      </div>
      {(strip || lost) && (
        <div className="ss__foot">
          {strip && (
            <p className="ss__strip">
              <b>
                Round {turns.round}
                {turns.current ? ` · ${turns.current}’s turn` : ""}
              </b>
              {turns.next?.[0] && <span> · Next: {turns.next[0]}</span>}
            </p>
          )}
          {lost && (
            <div className="ss__lostbar" role="status">
              <Icon name="warning" /> Lost contact with Wayside Table. Still showing the last thing.
            </div>
          )}
        </div>
      )}
    </main>
  );
}
