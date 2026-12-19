/**
 * Previously on, at the top of the GM's table (TB-010 to TB-014, SE-008; the
 * drawing's `coldOpen`).
 *
 * Where the story stopped last time, with **Read all of it**; the quests
 * still open; and how many cards rode onto this shelf. × hides it for this
 * session — once play starts the GM wants the board, not the preamble, and a
 * reload mid-session should not bring it back — remembered on this device
 * against this session, on the same key the old shelf used, so a GM who
 * dismissed it there is not asked again.
 *
 * It reads the cold open lane 4's session page reads (`useColdOpen`), so it
 * is its own request and its own failure: a failure says so with **Try
 * again** and no ×, because hiding an error is not hiding the recap (TB-014).
 * Nothing to recap draws nothing.
 */

import { useState } from "react";
import { Button, Icon } from "../../ui/index.js";
import { closingOf, useColdOpen } from "../../components/session/PreviouslyOn.jsx";
import { RecapText } from "../../wiki/RecapText.jsx";
import { sessionLabel } from "../../vocabulary.js";

const dismissKey = (sessionId) => `qb.coldopen.dismissed.${sessionId}`;

function readFlag(key) {
  try {
    return window.localStorage.getItem(key) === "1";
  } catch {
    return false;
  }
}

function writeFlag(key) {
  try {
    window.localStorage.setItem(key, "1");
  } catch {
    // Hidden for this page view; it simply will not persist.
  }
}

export function ColdOpen({ sessionId, routed }) {
  const cold = useColdOpen(sessionId);
  const [hidden, setHidden] = useState(() => readFlag(dismissKey(sessionId)));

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
  const data = cold.status === "done" ? cold.result : null;
  const recap = data?.previously_on;
  if (!recap || hidden) return null;

  const loops = data.open_loops ?? [];
  const carried = data.carried_count ?? 0;
  const last = closingOf(recap).slice(-1)[0] ?? "";
  const named = sessionLabel({ number: recap.number, title: recap.title });

  return (
    <section className="coldopen" aria-labelledby="coldopen-head">
      <span className="label" id="coldopen-head">
        <Icon name="recap" /> Previously on · {named}
        {recap.title && recap.number != null ? `, ${recap.title}` : ""}
      </span>
      <p>
        <RecapText text={last} links={recap.links} />{" "}
        <a className="linkish" {...routed(`/sessions/${recap.session_id}`)}>
          Read all of it
        </a>
      </p>
      {(loops.length > 0 || carried > 0) && (
        <div className="coldopen__more">
          {loops.length > 0 && (
            <span>
              <Icon name="quests" /> Open quests ({loops.length}):{" "}
              {loops.map((q, i) => (
                <span key={q.id}>
                  {i > 0 && " · "}
                  <b>{q.title}</b> <span className="faint">{q.new_last_time ? "new last time" : "open"}</span>
                </span>
              ))}
            </span>
          )}
          {carried > 0 && (
            <span>
              <Icon name="shelf" /> {carried === 1 ? "1 card" : `${carried} cards`} carried forward onto this shelf
            </span>
          )}
        </div>
      )}
      <Button
        size="sm"
        variant="ghost"
        className="coldopen__x"
        aria-label="Hide “Previously on” for this session"
        onClick={() => {
          setHidden(true);
          writeFlag(dismissKey(sessionId));
        }}
      >
        <Icon name="close" />
      </Button>
    </section>
  );
}
