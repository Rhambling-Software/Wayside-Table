/**
 * Table mode's own bar (TB-001, TB-002, TB-006, TB-007, TB-009, TB-043, TB-070's
 * bar; the drawing's `tmBar`).
 *
 * Table mode replaces the Book: no Contents, no footer, no live bar (IS-309 —
 * the live bar points *here*). The bar is the whole of the chrome:
 *
 *   ● Recording 1:42:17    whether the bot is recording this session, in a
 *                          word beside the dot, never the colour alone
 *   Session 14             the session, named by its number (TB-002, D86)
 *   Find  Ctrl K           tonight's cards, then the wiki (TB-006, TB-046)
 *   Players' view ↗        what the table sees, in a new tab (TB-007, D111)
 *   Recording…             the session page's panel, until Start and Stop
 *                          move into this bar (D35, lane 5's PR 6)
 *   End of session…        the sweep (TB-009)
 *   ?                      the keys (TB-043 to TB-045)
 *   Leave                  back to the session page (TB-001)
 *
 * On a phone it is the recording, the session and Leave (D34), and the word
 * "Recording" stays next to the dot.
 */

import { Button, Icon } from "../../ui/index.js";
import { hms, useSeconds } from "../../shell/usePoll.js";

function Clock({ since }) {
  const now = useSeconds();
  return <span className="clock">{hms(now * 1000 - Date.parse(since))}</span>;
}

export function RecordingState({ live, sessionId }) {
  const recording =
    live?.session?.id === sessionId && live?.recording?.state === "recording";
  if (!recording) {
    return (
      <span className="rec rec--idle">
        <span className="recdot" aria-hidden="true" />
        Not recording
      </span>
    );
  }
  return (
    <>
      <span className="rec">
        <span className="recdot recdot--live" aria-hidden="true" />
        Recording
      </span>
      {live.recording.since && <Clock since={live.recording.since} />}
    </>
  );
}

export function TableBar({
  sessionId,
  name,
  live,
  routed,
  gm = false,
  onFind,
  onSweep,
  onKeys,
}) {
  return (
    <header className="tm__bar qb">
      <RecordingState live={live} sessionId={sessionId} />
      <h1 className="tm__meta">{name}</h1>
      <div className="tm__acts">
        {gm && (
          <>
            <Button size="sm" onClick={onFind} aria-keyshortcuts="Control+K">
              <Icon name="search" /> Find <kbd className="kbd">Ctrl K</kbd>
            </Button>
            <Button
              size="sm"
              href={`/sessions/${sessionId}/table?view=players`}
              target="_blank"
              rel="noopener"
            >
              <Icon name="members" /> Players’ view <span aria-hidden="true">↗</span>
              <span className="sr-only"> (opens in a new tab)</span>
            </Button>
            <Button size="sm" {...routed(`/sessions/${sessionId}#recording`)}>
              <Icon name="record" /> Recording…
            </Button>
            <Button size="sm" onClick={onSweep}>
              <Icon name="prep" /> End of session…
            </Button>
            <Button size="sm" aria-label="Keys" onClick={onKeys}>
              ?
            </Button>
          </>
        )}
        <Button size="sm" className="tm__leave" {...routed(`/sessions/${sessionId}`)}>
          <Icon name="leave" /> <span className="tm__word">Leave</span>
        </Button>
      </div>
    </header>
  );
}
