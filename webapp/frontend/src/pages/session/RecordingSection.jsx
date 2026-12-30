/**
 * `## Recording`, the GM's (SE-094; D10, D35; #730, lane 4; redrawn in lane 5).
 *
 * Only on a session being confirmed or played (D10), only for the GM (every
 * endpoint behind the panel is theirs), and here as well as in Table mode's
 * bar, because the full panel — speakers, a track falling behind, another
 * session already live — needs the room (D35).
 *
 * It isn't there while the campaign's AI features are off (#1857).
 *
 * The section carries `id="recording"`, so the old recording page's redirect
 * (SH-007) still lands on it; and, before anything has been recorded, the
 * drawing's lead — "Not recorded yet." and the way to the table.
 */

import { useState } from "react";
import { Button, Icon, Section } from "../../ui/index.js";
import { useCampaignAi } from "../../hooks/useCampaignAi.js";
import { RECORDING } from "../../vocabulary.js";
import RecordingPanel from "./RecordingPanel.jsx";

/** Nothing has reached the backend: no audio, no status, no running time. */
export const nothingRecorded = (session) =>
  !session.audio_processing_status && !session.recorded_seconds && !session.recording_url;

export default function RecordingSection({ session, lead = true, first, routed, onChanged }) {
  // A room recording under way (a microphone, or a file going up) is not "not
  // recorded yet": the panel says so, and the line below stays out of the way.
  const [roomBusy, setRoomBusy] = useState(false);
  const ai = useCampaignAi(session.campaign_id);
  // With the campaign's AI features off nobody can record (#1857).
  if (!ai.on) return null;
  return (
    <Section
      first={first}
      id="recording"
      title={
        <>
          <Icon name="record" /> {RECORDING}
        </>
      }
    >
      {lead && !roomBusy && nothingRecorded(session) && (
        <div className="sess__reclead">
          <p className="muted sess__empty">Not recorded yet.</p>
          <Button {...routed(`/sessions/${session.id}/table`)}>
            Open the table <span aria-hidden="true">→</span>
          </Button>
        </div>
      )}
      <RecordingPanel session={session} onChanged={onChanged} routed={routed} onRoomBusy={setRoomBusy} needs={ai.recording} />
    </Section>
  );
}
