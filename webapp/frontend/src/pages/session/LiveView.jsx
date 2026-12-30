/**
 * A session being played (SESS-2; the drawing's `liveDoc`; #730, lane 4).
 *
 * SE-013's status with no colour, drawn: **Being played now**, a word and the
 * live colour. The way to the table is the page's first action (SE-005),
 * "Open the table" for everybody, and nobody is
 * asked whether they are in: none of that is any use after eight o'clock.
 *
 * The lead says when it started: the server's `started_at` since D116 (the
 * recording's start, or the poller at the confirmed time), and the confirmed
 * time for an older row without it. The drawing's "· four at the table" is not built: who is
 * present is Table mode's (lane 5), as This week already decided.
 */

import { Button, Icon, Section } from "../../ui/index.js";
import NotesPanel from "../../components/session/NotesPanel.jsx";
import { NOTES } from "../../vocabulary.js";
import { ManageMenu } from "./SessionHead.jsx";
import RecordingSection from "./RecordingSection.jsx";
import { useCampaignAi } from "../../hooks/useCampaignAi.js";
import { slotTime } from "./sessionText.js";

/**
 * "Started at 8:04 PM CDT." — the reader's clock, with its abbreviation (D17).
 * Since D116 the server stamps the moment play began (`started_at`, from the
 * recording's start or the poller); an older row without the stamp falls back
 * to the confirmed time, which is what it was before.
 */
export const liveLead = (session) => {
  const at = session.started_at ?? session.confirmed_time;
  return at ? `Started at ${slotTime(at)}.` : null;
};

export default function LiveView({ session, members, me, isGm, head, manage, routed, onChanged }) {
  const ai = useCampaignAi(session.campaign_id);
  return (
    <>
      {head(liveLead(session))}

      <div className="row-wrap sess__acts">
        <Button variant="primary" {...routed(`/sessions/${session.id}/table`)}>
          Open the table <span aria-hidden="true">→</span>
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

      <Section first={!isGm || !ai.on} id="notes" title={<><Icon name="note" /> {NOTES}</>}>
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
