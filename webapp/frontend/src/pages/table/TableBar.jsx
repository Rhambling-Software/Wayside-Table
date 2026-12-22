/**
 * Table mode's own bar (TB-001, TB-002, TB-006, TB-007, TB-008, TB-009,
 * TB-043, TB-070's bar, IS-323; the drawing's `tmBar`).
 *
 * Table mode replaces the Book: no Contents, no footer, no live bar (IS-309 —
 * the live bar points *here*). The bar is the whole of the chrome:
 *
 *   ● Recording 1:42:17    whether the bot is recording this session, in a
 *                          word beside the dot, never the colour alone
 *   Session 14             the session, named by its number (TB-002, D86),
 *   4 of 5 here            and who is in the voice channel (D120) when known
 *   Find  Ctrl K           tonight's cards, then the wiki (TB-006, TB-046)
 *   Players' view ↗        what the table sees, in a new tab (TB-007, D111)
 *   Turns                  the order of play (#1553)
 *   Show lines and veils   / Take them down, only while a screen is paired (#1555)
 *   Stop and end the session / Pause for a break, or Start recording, where the GM is (D35, TB1)
 *   Sweep the shelf…       the sweep (TB-009), by the name the session page
 *                          gives it; drawn as "End of session…" (IS-476)
 *   ?                      the keys (TB-043 to TB-045)
 *   Leave                  back to the session page (TB-001)
 *
 * The players' face has the state, the session and Leave (TABLE-2).
 *
 * On a phone it is the recording, the session and Leave (D34), and the word
 * "Recording" stays next to the dot; Start and Stop move to the foot of the
 * phone face.
 */

import { Button, Icon, cx } from "../../ui/index.js";
import { SWEEP_THE_SHELF } from "../../vocabulary.js";

export function TableBar({
  sessionId,
  name,
  sub,
  status,
  record,
  routed,
  gm = false,
  onFind,
  onSweep,
  onKeys,
  onScreen,
  onTurns,
  onLines,
  linesUp = false,
  linesBusy = false,
  className,
}) {
  return (
    <header className={cx("tm__bar qb", className)}>
      {status}
      <div className="tm__meta">
        <h1>{name}</h1>
        {sub && <span>{sub}</span>}
      </div>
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
            {onScreen && (
              <Button size="sm" onClick={onScreen}>
                <Icon name="reveal" /> Show on a screen
              </Button>
            )}
            {onTurns && (
              <Button size="sm" onClick={onTurns}>
                <Icon name="party" /> Turns
              </Button>
            )}
            {onLines && (
              <Button size="sm" busy={linesBusy} onClick={onLines}>
                <Icon name="reveal" /> {linesUp ? "Take them down" : "Show lines and veils"}
              </Button>
            )}
            {record}
            <Button size="sm" onClick={onSweep}>
              <Icon name="prep" /> {SWEEP_THE_SHELF}…
            </Button>
            <Button size="sm" aria-label="Show keys" onClick={onKeys}>
              ?
            </Button>
          </>
        )}
        <Button size="sm" className="tm__leave" {...routed(`/sessions/${sessionId}`)}>
          <Icon name="leave" /> <span className="tm__word">Leave the table</span>
        </Button>
      </div>
    </header>
  );
}
