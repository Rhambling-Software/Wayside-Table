/**
 * "A recording you already have", on its own (#1541): for a session that was
 * played and never recorded, where the microphone and Discord are not offered
 * (D10: both need a session that is confirmed or in progress) but a file of
 * the evening can still be added. The same upload as the recording panel's,
 * so a half-sent file resumes and a refused one says why.
 *
 * The session is already played, so finishing the upload does not end it.
 *
 * A session can be marked played before its microphone recording was finished
 * (#1727). That recording is said here, with a way to end it; a file added
 * instead goes after it.
 */

import { useRef } from "react";
import AiNeeds from "../../components/AiNeeds.jsx";
import { sessionLabel } from "../../vocabulary.js";
import { FilePart, MicPart, Sent, useEndHere, useFollowElsewhere, useRoomStatus } from "./RoomRecording.jsx";
import { ACCEPT, leftOpen } from "./roomRecording.js";
import { useFileUpload } from "./useFileUpload.js";
import { useRoomRecorder } from "./useRoomRecorder.js";
import "./RecordingPanel.css";

/** A played session with nothing recorded and no transcript: the one place a file is offered here. */
export const canAddRecording = (session) =>
  session.status === "completed" &&
  !session.audio_processing_status &&
  !session.recorded_seconds &&
  !session.recording_url &&
  !session.recording_source &&
  !(session.transcript ?? "").trim();

export default function RecordingUpload({ session, onChanged, needs = null }) {
  const { room, holder, refresh } = useRoomStatus(session.id);
  const file = useFileUpload(session.id, { onChanged, onSettled: refresh, endSession: false });
  // Marked played while this device was still recording it (#1726): its Stop is here.
  const mic = useRoomRecorder(session.id, { onChanged, onSettled: refresh, label: sessionLabel(session) });
  const picker = useRef(null);
  const resuming = useRef(null);
  const left = leftOpen(room, session, holder);
  useFollowElsewhere(left, mic, refresh);
  const { ending, endHere, banner } = useEndHere(session.id, left, { endSession: false, onChanged, refresh });
  const micLeft = left?.last.kind === "mic" && !file.active && file.status !== "done" ? left : null;

  const openPicker = (existing = null) => {
    resuming.current = existing;
    picker.current?.click();
  };
  const chooseFile = (ev) => {
    const f = ev.target.files?.[0];
    const existing = resuming.current;
    resuming.current = null;
    ev.target.value = "";
    if (f) file.choose(f, existing);
  };

  if (mic.active || mic.status === "done") {
    return <div className="recp">{mic.active ? <MicPart mic={mic} end={false} /> : <Sent />}</div>;
  }

  // Still being recorded somewhere else (#1728): a file added now would stop it.
  if (micLeft?.elsewhere) {
    return (
      <div className="recp">
        <MicPart mic={mic} left={micLeft} end={false} canStart={false} />
      </div>
    );
  }

  return (
    <div className="recp">
      {micLeft && (
        <>
          <MicPart mic={mic} left={micLeft} end={false} canStart={false} ending={ending} onEndHere={endHere} />
          {banner}
        </>
      )}
      <p className="recp__line">
        <b>A recording you already have</b>
      </p>
      <p className="form__hint recp__line">Upload a file recorded somewhere else. It can be an .mp3, .m4a or .wav.</p>
      {micLeft && (
        <p className="form__hint recp__line">It goes after what the microphone recorded, in the same recording.</p>
      )}
      {needs && !left && file.status === "idle" ? (
        <AiNeeds reason={needs} className="recp__line" />
      ) : (
      <FilePart
        file={file}
        left={left?.last.kind === "file" ? left : null}
        onChoose={() => openPicker()}
        onResumeOld={() => openPicker(left?.last)}
      />
      )}
      <input
        ref={picker}
        type="file"
        accept={ACCEPT}
        hidden
        tabIndex={-1}
        aria-label="Choose a recording"
        onChange={chooseFile}
      />
    </div>
  );
}
