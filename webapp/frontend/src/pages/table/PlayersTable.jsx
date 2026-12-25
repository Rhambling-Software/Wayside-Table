/**
 * The players' face of Table mode (TABLE-2, TB-098 to TB-112, IS-013; the
 * drawing's `tablePlayer`; lane 5, #731).
 *
 * Phone-first, and open to any member — and to a GM, as the Players' view
 * (D111). Deliberately bare (D121): what the GM has shown, newest first, and
 * last session's recap. No notes, no scenes, no way to take anything back, no
 * keys. One column at every width (IS-013).
 *
 * **Polled, not pushed (TB-105, TB-112).** A reveal is a deliberate act and
 * lands within eight seconds; the page also asks on focus and when it becomes
 * visible again. The shared screen (TABLE-3) is the one surface that would
 * want push, and it is a seam (D115).
 *
 * **A failed poll keeps the list (TB-104).** Once anything has loaded, a poll
 * that fails leaves it on screen and says how old it is — a blank screen
 * would read as "the GM has not shown us anything". Before anything has
 * loaded it says so, and keeps trying (TB-107).
 *
 * **Previously on folds away and comes back (TB-098 to TB-101)** rather than
 * being dismissed: a player who puts it aside before the game wants it back
 * during it. The fold is remembered on this device, apart from the GM's ×.
 *
 * The bar says whether the session is being recorded, from the campaign's
 * member-readable live read — a player cannot open the GM's stream.
 *
 * **Flag something quietly (IS-205 in Table mode, D115, T4(a); lane 7).** A
 * block button at the foot of the column, as drawn, opening the one flag
 * dialog about this session: anonymous, into Table rules & safety's queue.
 * The GM's own face has the quiet count there instead; the Players' view keeps
 * the button, because it is what the players see.
 */

import { useCallback, useEffect, useState } from "react";
import { Busy, Button, Icon } from "../../ui/index.js";
import { fetchSessionReveals } from "../../api/shelf.js";
import { fetchTurns, turnLines } from "../../api/turns.js";
import { closingOf, useColdOpen } from "../../components/session/PreviouslyOn.jsx";
import { RecapText } from "../../wiki/RecapText.jsx";
import { useSeconds } from "../../shell/usePoll.js";
import { FlagConcern } from "../safety/FlagConcern.jsx";
import { TableBar } from "./TableBar.jsx";
import { TableFrame } from "./TableFrame.jsx";
import "./TurnsPanel.css";

const POLL_MS = 8000;

const foldKey = (sessionId) => `qb.coldopen.collapsed.${sessionId}`;

function readFold(sessionId) {
  try {
    return window.localStorage.getItem(foldKey(sessionId)) === "1";
  } catch {
    return false;
  }
}

function writeFold(sessionId, folded) {
  try {
    if (folded) window.localStorage.setItem(foldKey(sessionId), "1");
    else window.localStorage.removeItem(foldKey(sessionId));
  } catch {
    // Folded for this page view; it simply will not be remembered.
  }
}

/** "40 seconds ago", "3 minutes ago" — rounded, so it does not flicker. */
export function agoWords(ms) {
  const s = Math.max(0, Math.floor(ms / 1000));
  if (s < 10) return "a few seconds ago";
  if (s < 60) return `${Math.floor(s / 10) * 10} seconds ago`;
  const m = Math.floor(s / 60);
  return m === 1 ? "1 minute ago" : `${m} minutes ago`;
}

const shownAt = (iso) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit", timeZoneName: "short" });
};

/** The state line under the bar when polls have started failing (TB-104). */
function Stale({ since }) {
  const now = useSeconds();
  return (
    <div className="stale">
      <Icon name="warning" />
      {/* Only the fact is a live region; the age ticks, and is not re-read. */}
      <span>
        <span role="status">Wayside Table lost the connection and is trying again.</span> What you see is from{" "}
        {agoWords(now * 1000 - since)}.
      </span>
    </div>
  );
}

/** Previously on, folding away and back (TB-098 to TB-101). */
function Recap({ sessionId }) {
  const cold = useColdOpen(sessionId);
  const [folded, setFolded] = useState(() => readFold(sessionId));
  const fold = (on) => {
    setFolded(on);
    writeFold(sessionId, on);
  };

  if (cold.failed) {
    return (
      <section className="coldopen coldopen--err" aria-label="Previously on">
        <span className="label">
          <Icon name="recap" /> Previously on
        </span>
        <p>
          <Icon name="warning" /> Last session’s recap wouldn’t load.
        </p>
        <div>
          <Button size="sm" onClick={cold.retry}>
            Try again
          </Button>
        </div>
      </section>
    );
  }
  const recap = cold.status === "done" ? cold.result?.previously_on : null;
  if (!recap) return null;
  const last = closingOf(recap).slice(-1)[0] ?? "";

  if (folded) {
    return (
      <div>
        <button type="button" className="linkish linkish--block coldfold" aria-expanded="false" onClick={() => fold(false)}>
          <Icon name="recap" /> Show “Previously on”
        </button>
      </div>
    );
  }
  return (
    <section className="coldopen coldopen--player" aria-labelledby="recap-head">
      <span className="label" id="recap-head">
        <Icon name="recap" /> Previously on
      </span>
      <p>
        <RecapText text={last} links={recap.links} />
      </p>
      <div>
        <Button size="sm" variant="ghost" aria-expanded="true" onClick={() => fold(true)}>
          Hide “Previously on”
        </Button>
      </div>
    </section>
  );
}

/** What has been shown, polled; a failure keeps the last good list (TB-102 to TB-112). */
function useShown(sessionId) {
  const [got, setGot] = useState({ id: null, reveals: null, at: null, failing: false, error: false });

  const load = useCallback(
    () =>
      fetchSessionReveals(sessionId)
        .then((data) =>
          setGot({ id: sessionId, reveals: Array.isArray(data) ? data : [], at: Date.now(), failing: false, error: false }),
        )
        .catch(() =>
          setGot((g) =>
            g.id === sessionId && g.reveals
              ? { ...g, failing: true }
              : { id: sessionId, reveals: null, at: null, failing: true, error: true },
          ),
        ),
    [sessionId],
  );

  useEffect(() => {
    load();
    const onVisible = () => {
      if (document.visibilityState === "visible") load();
    };
    const tick = setInterval(() => document.visibilityState !== "hidden" && load(), POLL_MS);
    window.addEventListener("focus", load);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      clearInterval(tick);
      window.removeEventListener("focus", load);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [load]);

  return got.id === sessionId ? got : { reveals: null, at: null, failing: false, error: false };
}

/** The fight, polled with the reveals; a failure keeps the last answer and says nothing (the reveals' own banner says the connection is gone). */
function useFight(sessionId) {
  const [got, setGot] = useState({ id: null, fight: null });
  useEffect(() => {
    let alive = true;
    const load = () =>
      fetchTurns(sessionId)
        .then((fight) => alive && setGot({ id: sessionId, fight }))
        .catch(() => {});
    load();
    const tick = setInterval(() => document.visibilityState !== "hidden" && load(), POLL_MS);
    return () => {
      alive = false;
      clearInterval(tick);
    };
  }, [sessionId]);
  return got.id === sessionId ? got.fight : null;
}

/** Whether this session is being recorded, as far as a member can tell. */
function recordingOf(live, sessionId) {
  if (live?.session?.id !== sessionId) return "none";
  return live?.recording?.state ?? "none";
}

export function PlayersTable({ session, name, live, routed, title }) {
  const sessionId = session.id;
  const shown = useShown(sessionId);
  const reveals = shown.reveals
    ? [...shown.reveals].sort((a, b) => Date.parse(b.revealed_at) - Date.parse(a.revealed_at))
    : null;
  const state = recordingOf(live, sessionId);
  const turns = turnLines(useFight(sessionId));

  // The dot shows; the words beside the session say it (the drawing's
  // "Dana is recording" — no reading says who pressed Start, so it names
  // the fact rather than a person).
  const status =
    state === "recording" ? (
      <span className="rec">
        <span className="recdot recdot--live" aria-hidden="true" />
      </span>
    ) : state === "stale" ? (
      <span className="rec rec--idle">
        <span className="recdot" aria-hidden="true" />
      </span>
    ) : null;
  const sub =
    state === "recording" ? "The bot is recording" : state === "stale" ? "Recording, but the bot hasn’t sent an update lately" : null;

  const bar = (
    <TableBar className="tm__bar--players" sessionId={sessionId} name={name} sub={sub} status={status} routed={routed} />
  );

  // What has been shown since this page opened, for a reader who can't see it
  // arrive: the newest one, by its title (#1735).
  const [heard, setHeard] = useState({ id: null, seen: null, said: "" });
  if (reveals && (heard.id !== sessionId || reveals.some((r) => !heard.seen.has(r.id)))) {
    const fresh = heard.id === sessionId ? reveals.filter((r) => !heard.seen.has(r.id)) : [];
    setHeard({
      id: sessionId,
      seen: new Set([...(heard.id === sessionId ? heard.seen : []), ...reveals.map((r) => r.id)]),
      said: fresh.length ? `Shown to the table: ${fresh.map((r) => r.title).join(", ")}` : "",
    });
  }

  let list;
  if (reveals === null && !shown.error) {
    list = <Busy>Loading…</Busy>;
  } else if (reveals === null) {
    list = (
      <p className="stale stale--block" role="status">
        <Icon name="warning" /> This page couldn’t reach Wayside Table. Nothing has loaded yet, and it’s trying again.
      </p>
    );
  } else if (reveals.length === 0) {
    list = (
      <p className="faint tmp__none">
        Nothing shown to the table yet. What your GM shows appears here.
      </p>
    );
  } else {
    list = (
      <div className="tmp__stack">
        {reveals.map((r) => (
          <article key={r.id} className="pc" aria-labelledby={`pc-${r.id}`}>
            <span className="tag tag--on">{shownAt(r.revealed_at)}</span>
            <h3 className="pc__title" id={`pc-${r.id}`}>
              {r.title}
            </h3>
            {r.player_text && <p className="pc__line">{r.player_text}</p>}
          </article>
        ))}
      </div>
    );
  }

  return (
    <TableFrame bar={bar} title={title} bodyClass="tmp__body">
      {shown.failing && shown.at != null && <Stale since={shown.at} />}
      <div className="tmp">
        {turns && (
          <section className="tt__strip" aria-label="Turns">
            <b>{turns.headline}</b>
            {turns.next && <span className="faint">{turns.next}</span>}
          </section>
        )}
        <Recap sessionId={sessionId} />
        <section aria-labelledby="ontable-head">
          <div className="tmp__head">
            <h2 id="ontable-head">Shown to the table</h2>
            {reveals && <span className="faint">{reveals.length} shown</span>}
          </div>
          <p className="sr-only" role="status">
            {heard.said}
          </p>
          {list}
        </section>
        <FlagConcern
          campaignId={session.campaign_id}
          session={{ id: sessionId, label: name }}
          label="Flag something quietly"
          block
        />
      </div>
    </TableFrame>
  );
}
