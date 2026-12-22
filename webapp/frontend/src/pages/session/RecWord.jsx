/**
 * The recording's state in a word (SE-029, SE-030, IS-295), for the session
 * page's panel and Table mode's bar alike: a dot, and always a word beside it
 * — never the colour alone. "Status unknown" until the recorder has answered
 * once, rather than a "Not recording" nobody has been told (#377).
 */

import { hms, useSeconds } from "../../shell/usePoll.js";

/** "1:42:17", ticking; its own component so one second does not redraw a page. */
export function RecClock({ since }) {
  const now = useSeconds();
  return <span className="clock">{hms(now * 1000 - since)}</span>;
}

export function RecWord({ rec, mic = false }) {
  // The bot is not recording, but a microphone is (#1541): never "Not recording".
  if (!rec.isLive && mic) {
    return (
      <span className="rec">
        <span className="recdot recdot--live" aria-hidden="true" />
        Recording from a microphone
      </span>
    );
  }
  if (rec.isLive) {
    return (
      <>
        <span className="rec">
          <span className="recdot recdot--live" aria-hidden="true" />
          Recording
        </span>
        {rec.since != null && <RecClock since={rec.since} />}
      </>
    );
  }
  return (
    <span className={rec.known ? "rec rec--idle" : "rec rec--unknown"}>
      <span className="recdot" aria-hidden="true" />
      {rec.known ? "Not recording" : "Status unknown"}
    </span>
  );
}
