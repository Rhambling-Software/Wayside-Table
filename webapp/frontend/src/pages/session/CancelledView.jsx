/**
 * A cancelled session (SESS-5; the drawing's `cancelledDoc`; D9; #730).
 *
 * "A cancelled session is a fact, not a workspace." Four things: the title,
 * when it would have been, why it was called off (D101), and somewhere for its
 * notes to go. **Nothing else** — no loot, no recording controls (D10), no
 * calendar (D9), no times — because what the old page showed here was
 * whatever the other states left running on it, including a recording panel
 * that still offered Start.
 *
 * Moving the notes is anyone's: the table note is everyone's to write (D97),
 * so moving it is too. Putting the session back on the calendar is the GM's.
 */

import { useState } from "react";
import { Banner, Button, Icon, Section } from "../../ui/index.js";
import { THE_NOTES_FROM_IT, WHY, sessionLabel } from "../../vocabulary.js";
import MoveNotes from "./MoveNotes.jsx";
import { dayOfYear, longWhen } from "./sessionText.js";

/** When it would have been: the time it had, or the one it was pencilled for. */
const wouldHaveBeen = (session) =>
  session.confirmed_time ?? (session.time_slots?.length === 1 ? session.time_slots[0].proposed_time : null);

/** "Would have been Monday, July 14 at 8:00 PM CDT." — the reader's own (D17). */
export function cancelledLead(session) {
  const at = wouldHaveBeen(session);
  return at ? `Would have been ${longWhen(at)}.` : "It was called off before a time was agreed.";
}

/** "Cancelled by Dana, July 14." — whichever halves are known. */
export function cancelledBy(session) {
  const who = session.cancelled_by?.name?.split(" ")[0] ?? null;
  const when = session.cancelled_at ? dayOfYear(session.cancelled_at) : null;
  if (who && when) return `Cancelled by ${who}, ${when}.`;
  if (who) return `Cancelled by ${who}.`;
  if (when) return `Cancelled on ${when}.`;
  return null;
}

/** The sections this view draws, for the Contents: only the ones it has. */
export function cancelledSections(session, hasNote) {
  return [
    ...(session.cancel_reason || cancelledBy(session) ? [{ id: "why", label: WHY }] : []),
    ...(hasNote ? [{ id: "notes", label: THE_NOTES_FROM_IT }] : []),
  ];
}

export default function CancelledView({ session, isGm, head, notes, onPutBack, routed }) {
  const note = notes.status === "done" ? (notes.result?.table?.content ?? "") : "";
  const hasNote = Boolean(note.trim());
  const by = cancelledBy(session);
  const [moving, setMoving] = useState(false);
  const [moved, setMoved] = useState(null);

  const putBack = isGm && (
    <Button variant="ghost" onClick={onPutBack}>
      Put it back on the calendar
    </Button>
  );

  return (
    <>
      {head(cancelledLead(session))}

      {moved && (
        <Banner
          kind="quiet"
          className="sess__said"
          title={`The notes are in ${sessionLabel(moved)} now`}
          actions={
            <Button size="sm" {...routed(`/sessions/${moved.id}`)}>
              Open {sessionLabel(moved)}
            </Button>
          }
        >
          They replaced its table note.
        </Banner>
      )}

      {/* Without a note to move, the GM's way back to the calendar has no
          section to sit in; it sits under the lead instead. */}
      {!hasNote && putBack && <div className="row-wrap sess__acts">{putBack}</div>}

      {(session.cancel_reason || by) && (
        <Section first id="why" title={<><Icon name="note" /> {WHY}</>}>
          {session.cancel_reason && <p className="prose sess__reason">{session.cancel_reason}</p>}
          {by && <p className="form__hint sess__by">{by}</p>}
        </Section>
      )}

      {hasNote && (
        <Section
          first={!(session.cancel_reason || by)}
          id="notes"
          title={<><Icon name="note" /> {THE_NOTES_FROM_IT}</>}
        >
          <p className="muted sess__empty">
            Somebody wrote half a page before it was called off. It can go into another session
            rather than sitting here on one that never happened.
          </p>
          <div className="row-wrap sess__acts">
            <Button onClick={() => setMoving(true)}>Move these notes into another session…</Button>
            {putBack}
          </div>
        </Section>
      )}

      {moving && (
        <MoveNotes
          source={session}
          note={note}
          onClose={() => setMoving(false)}
          onMoved={(into) => {
            setMoving(false);
            setMoved(into);
          }}
        />
      )}
    </>
  );
}
