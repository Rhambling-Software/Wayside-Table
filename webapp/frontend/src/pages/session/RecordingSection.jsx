/**
 * `## Recording`, the GM's (SE-094; D10, D35; #730, lane 4).
 *
 * Only on a session being confirmed or played (D10), only for the GM (every
 * endpoint behind the panel is theirs), and here rather than only in Table
 * mode, because the full panel — speakers, the timeline warning, another
 * session already live — needs the room (D35).
 *
 * **The panel is the existing `RecordingPanel`, unchanged**: lane 5 redraws
 * it. What this adds is the section it sits in, with `id="recording"`, so the
 * old recording page's redirect (SH-007) and the shelf's link still land on
 * it; and, before anything has been recorded, the drawing's lead — "Not
 * recorded yet." and the way to the table, where recording starts.
 */

import { Button, Icon, Section } from "../../ui/index.js";
import RecordingPanel from "../../components/RecordingPanel.jsx";
import { RECORDING } from "../../vocabulary.js";

/** Nothing has reached the backend: no audio, no status, no running time. */
export const nothingRecorded = (session) =>
  !session.audio_processing_status && !session.recorded_seconds && !session.recording_url;

export default function RecordingSection({ session, lead = true, first, routed, onChanged }) {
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
      {lead && nothingRecorded(session) && (
        <div className="sess__reclead">
          <p className="muted sess__empty">Not recorded yet.</p>
          <Button {...routed(`/sessions/${session.id}/table`)}>
            Open the table <span aria-hidden="true">→</span>
          </Button>
        </div>
      )}
      <RecordingPanel
        session={session}
        isGm
        campaign={null}
        onSessionChange={onChanged}
        anchorId={null}
      />
    </Section>
  );
}
