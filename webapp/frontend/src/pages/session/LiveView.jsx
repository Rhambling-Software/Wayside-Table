/**
 * A session being played (SESS-2; the drawing's `liveDoc`; #730, lane 4).
 *
 * SE-013's status with no colour, drawn: **Being played now**, a word and the
 * live colour. The way to the table is the page's first action (SE-005) —
 * "Open the table" for the GM, "At the table" for a player — and nobody is
 * asked whether they are in: none of that is any use after eight o'clock.
 *
 * The lead says when it started. The server keeps no stamp of the moment play
 * began — `in_progress` is set by the reminder task at the confirmed time — so
 * it is the confirmed time, and says "at" rather than claiming a minute it
 * does not know. The drawing's "· four at the table" is not built: who is
 * present is Table mode's (lane 5), as This week already decided.
 */

import { Button, Icon, Section } from "../../ui/index.js";
import NotesPanel from "../../components/session/NotesPanel.jsx";
import { NOTES } from "../../vocabulary.js";
import { ManageMenu } from "./SessionHead.jsx";
import RecordingSection from "./RecordingSection.jsx";
import { slotTime } from "./sessionText.js";

/** "Started at 8:00 PM CDT." — the reader's clock, with its abbreviation (D17). */
export const liveLead = (session) =>
  session.confirmed_time ? `Started at ${slotTime(session.confirmed_time)}.` : null;

export default function LiveView({ session, members, me, isGm, head, manage, routed, onChanged }) {
  return (
    <>
      {head(liveLead(session))}

      <div className="row-wrap sess__acts">
        <Button variant="primary" {...routed(`/sessions/${session.id}/table`)}>
          {isGm ? "Open the table" : "At the table"} <span aria-hidden="true">→</span>
        </Button>
        {isGm && (
          <span className="sess__manageat">
            <ManageMenu groups={manage.groups} />
          </span>
        )}
      </div>

      {isGm && (
        <RecordingSection
          first
          lead={false}
          session={session}
          routed={routed}
          onChanged={onChanged}
        />
      )}

      <Section first={!isGm} id="notes" title={<><Icon name="note" /> {NOTES}</>}>
        <NotesPanel
          sessionId={session.id}
          isGm={isGm}
          me={me}
          members={members}
          placeholder="Anything worth remembering from tonight"
        />
      </Section>
    </>
  );
}
