/**
 * Recording the room, as the recording panel draws it (#1541, D392; lane 4,
 * `?only=roommic`: `micPanel` and `filePanel`).
 *
 * The head (the state in a word, the one button) and the body under it for the
 * two sources that are not Discord. What each state says is `roomRecording.js`;
 * what happens is `useRoomRecorder` and `useFileUpload`.
 */

import { useCallback, useEffect, useState } from "react";
import { Banner, Button, Icon } from "../../ui/index.js";
import { hms, usePoll } from "../../shell/usePoll.js";
import { closeRoomPart, fetchRoomRecording, finishRoomRecording } from "../../api/roomRecording.js";
import { leftWords, megabytes, sentLine, stoppedAt, uploadLine, waitingLine } from "./roomRecording.js";
import { holderOf } from "./recordingMark.js";
import "./RoomRecording.css";

/**
 * What Wayside Table holds of this session's room recording, and who is making it (`recordingMark.js`); read again on
 * `refresh`. With nothing read yet a failure is "nothing"; after that the last reading stays.
 */
export function useRoomStatus(sessionId, on = true) {
  const [got, setGot] = useState({ id: null, room: null, holder: null });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!on || !sessionId) return undefined;
    let gone = false;
    fetchRoomRecording(sessionId)
      .then((room) => !gone && setGot({ id: sessionId, room, holder: holderOf(sessionId, room) }))
      .catch(() => !gone && setGot((was) => (was.id === sessionId ? was : { id: sessionId, room: null, holder: null })));
    return () => {
      gone = true;
    };
  }, [sessionId, on, tick]);
  const mine = got.id === sessionId;
  const refresh = useCallback(() => setTick((n) => n + 1), []);
  return { room: mine ? got.room : null, holder: mine ? got.holder : null, refresh };
}

/** Keep reading while a microphone this page doesn't hold has the recording open: it stops, or goes quiet (#1728). */
export function useFollowElsewhere(left, mic, refresh) {
  const on = Boolean(left?.open && left.last.kind === "mic" && !mic.active && mic.status !== "starting");
  usePoll(refresh, 15_000, { on });
}

/** "End the recording here": what an earlier page sent is the whole recording. */
export function useEndHere(sessionId, left, { endSession, onChanged, refresh }) {
  const [ending, setEnding] = useState(false);
  const [problem, setProblem] = useState(null);
  const endHere = async () => {
    setEnding(true);
    setProblem(null);
    try {
      if (left?.open) await closeRoomPart(sessionId, left.last.seq);
      await finishRoomRecording(sessionId, { endSession });
      await onChanged?.();
      refresh();
    } catch (e) {
      setProblem(e?.message || "Try again.");
    } finally {
      setEnding(false);
    }
  };
  const banner = problem && (
    <Banner kind="warn" title="Wayside Table couldn’t end the recording">
      {problem}
    </Banner>
  );
  return { ending, endHere, banner };
}

export function Level({ level }) {
  return (
    <span className="lvl" role="img" aria-label="Microphone level">
      {Array.from({ length: 12 }, (_, i) => (
        <span key={i} className={`lvl__b${i < level ? " lvl__b--on" : ""}${i >= 10 && i < level ? " lvl__b--hot" : ""}`} />
      ))}
    </span>
  );
}

export function Progress({ value, label }) {
  const pct = Math.max(0, Math.min(100, Math.round(value * 100)));
  return (
    <div className="prog" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label={label}>
      <span style={{ width: `${pct}%` }} />
    </div>
  );
}

const Word = ({ live, spin, children }) =>
  live ? (
    <span className="rec">
      <span className="recdot recdot--live" aria-hidden="true" />
      {children}
    </span>
  ) : (
    <span className="rec rec--idle">
      {spin ? <span className="spin" aria-hidden="true" /> : <span className="recdot" aria-hidden="true" />}
      {spin ? " " : null}
      {children}
    </span>
  );

/** The recording that has been sent, until the transcript is back (also what a refreshed page reads). */
export function Sent({ name }) {
  return (
    <Banner kind="quiet" title={name ? `${name} is uploaded` : "The recording is sent"}>
      Wayside Table is telling the voices apart; you’ll name them on the session page when it’s done.
    </Banner>
  );
}

/**
 * The microphone's states: recording, muted, offline, sending, on another device, stopped, blocked, idle. `canStart` is off on a session
 * already played: the microphone can't add to it, only end what it recorded (D10).
 */
export function MicPart({ mic, left, end, onEndHere, ending, routed, canStart = true }) {
  const others = left && !mic.active && mic.status !== "done" ? left : null;
  const elsewhere = others?.elsewhere ?? null;
  const stopped = elsewhere ? null : others;
  const live = mic.status === "recording";
  const sending = mic.status === "stopping";

  let head;
  let act = null;
  if (live) {
    head = (
      <>
        <Word live>Recording</Word>
        <span className="clock">{hms(mic.elapsed * 1000)}</span>
      </>
    );
    act = (
      <Button className="btn--stop" onClick={() => mic.stop({ end })}>
        <Icon name="record" /> Stop recording
      </Button>
    );
  } else if (sending) {
    head = <Word spin>Sending the end of the recording</Word>;
  } else if (elsewhere) {
    head = <Word live>{elsewhere === "tab" ? "Recording in another tab" : "Recording on another device"}</Word>;
    act = mic.elsewhere || !canStart ? null : (
      <Button busy={mic.status === "starting"} onClick={mic.takeOver}>
        Take over
      </Button>
    );
  } else {
    head = <Word>Not recording</Word>;
    // One device, one microphone: it is recording another session (#1726).
    act = mic.elsewhere || !canStart ? null : (
      <Button variant="primary" busy={mic.status === "starting"} onClick={mic.start}>
        <Icon name="record" /> {stopped ? "Record the rest" : "Start recording"}
      </Button>
    );
  }

  const left_s = Math.max(0, mic.elapsed - mic.sentSeconds);
  return (
    <>
      <div className="recp__head">
        {head}
        <span className="grow" />
        {act}
      </div>

      {canStart && mic.elsewhere && (
        <Banner
          kind="warn"
          title={`This device is recording ${mic.elsewhere.label ?? "another session"}`}
          actions={
            routed ? (
              <Button size="sm" {...routed(`/sessions/${mic.elsewhere.sessionId}#recording`)}>
                Open the recording
              </Button>
            ) : undefined
          }
        >
          Stop that recording before you start another.
        </Banner>
      )}

      {mic.status === "blocked" && (
        <Banner kind="warn" title="The browser blocked the microphone">
          Allow the microphone for this site in the browser’s settings, then start recording.
        </Banner>
      )}

      {mic.problem && (
        <Banner
          kind="warn"
          title={mic.problem.title}
          actions={
            live || sending ? (
              <Button size="sm" onClick={mic.retry}>
                Try again
              </Button>
            ) : undefined
          }
        >
          {mic.problem.text}
        </Banner>
      )}

      {(live || sending) && mic.offline && (
        <Banner kind="warn" title="Wayside Table can’t reach the server">
          {live
            ? "This device keeps recording and sends the rest when the connection is back."
            : "The rest is sent when the connection is back."}
        </Banner>
      )}

      {live && mic.muted && (
        <Banner kind="warn" title="The microphone is muted">
          A phone call or another app may be using it. Nothing is heard until it’s free.
        </Banner>
      )}

      {elsewhere && canStart && !mic.elsewhere && (
        <Banner kind="warn" title={`Taking over stops the other ${elsewhere === "tab" ? "tab" : "device"}`}>
          What it hasn’t sent yet is lost. Wayside Table has everything up to {stoppedAt(others.seconds)}.
        </Banner>
      )}
      {elsewhere && !canStart && (
        <Banner kind="quiet" title={`Stop the recording ${elsewhere === "tab" ? "in the other tab" : "on the other device"}`}>
          Wayside Table has everything up to {stoppedAt(others.seconds)}. The transcript starts when it stops.
        </Banner>
      )}

      {live && (
        <>
          <div className="row-wrap">
            <Level level={mic.level} />
            <span className="form__hint">
              {mic.quiet ? (
                <>
                  <Icon name="warning" /> Very quiet. Put this device in the middle of the table.
                </>
              ) : (
                "This device’s microphone"
              )}
            </span>
          </div>
          <p className="form__hint recp__line recp__line--dot">
            <span className={`dot dot--${mic.offline ? "maybe" : "yes"}`} aria-hidden="true" />
            {mic.offline
              ? waitingLine(mic.sentSeconds, mic.elapsed)
              : `${mic.sentSeconds > 0 ? `${sentLine(mic.sentSeconds)} ` : ""}Keep Wayside Table open. You can use its other pages, and the screen stays on while it records.`}
          </p>
        </>
      )}

      {sending && (
        <>
          {mic.progress != null && <Progress value={mic.progress} label="Sending the recording" />}
          <p className="form__hint recp__line">
            {left_s >= 1 ? `${leftWords(left_s)} left to send. ` : ""}Keep Wayside Table open until it’s done.
          </p>
        </>
      )}

      {stopped && !live && !sending && (
        <>
          <Banner
            kind="warn"
            title={`The recording ${stopped.here ? "on this device " : ""}stopped at ${stoppedAt(stopped.seconds)}`}
          >
            {stopped.here
              ? "Wayside Table was closed or the device went to sleep."
              : "Nothing has arrived since then from the device that was recording."}{" "}
            Everything up to {stoppedAt(stopped.seconds)} is saved.
          </Banner>
          {canStart && !mic.elsewhere && <p className="form__hint recp__line">Record the rest adds to the same recording.</p>}
          <div className="row-wrap">
            <Button variant="ghost" busy={ending} onClick={onEndHere}>
              End the recording here
            </Button>
          </div>
        </>
      )}
    </>
  );
}

/** A file's states: choosing, sending, stopped, refused, uploaded. */
export function FilePart({ file, left, onChoose, onResumeOld }) {
  const old = left && !file.active && file.status !== "done" ? left : null;
  const name = (old ? old.last.filename : file.name) ?? "the file";
  const wrong = file.status === "wrong";

  let word = "Not recording";
  if (file.status === "sending" || file.status === "paused" || old) word = "Uploading a recording";
  if (file.status === "done") word = "Uploaded";
  const choose = (
    <Button variant="primary" busy={file.status === "sending" && file.sent === 0 && !file.size} onClick={onChoose}>
      <Icon name="add" /> Choose a file…
    </Button>
  );
  const showChoose = file.status === "idle" && !old;

  const cancel = (
    <div className="row-wrap">
      <Button variant="ghost" busy={file.cancelling} onClick={() => file.cancel(left?.last.seq)}>
        Cancel upload
      </Button>
    </div>
  );
  const at = file.status === "paused" ? file.sent : (old?.last.bytes_received ?? 0);
  return (
    <>
      <div className="recp__head">
        <Word>{word}</Word>
        <span className="grow" />
        {showChoose && choose}
      </div>

      {file.problem && file.status !== "wrong" && (
        <Banner kind="warn" title={file.problem.title}>
          {file.problem.text}
        </Banner>
      )}

      {wrong && (
        <Banner
          kind="warn"
          title={file.problem?.title ?? "Wayside Table can’t use this file"}
          actions={
            <Button size="sm" onClick={old ? onResumeOld : onChoose}>
              Choose a file
            </Button>
          }
        >
          {file.problem?.text}
        </Banner>
      )}

      {file.status === "sending" && file.size > 0 && (
        <>
          <p className="recp__line">
            <b>{file.name}</b> <span className="faint">· {uploadLine(file.sent, file.size, file.bytesPerSecond)}</span>
          </p>
          <Progress value={file.sent / file.size} label={`Uploading ${file.name}`} />
          {file.sent < file.size && cancel}
        </>
      )}

      {(file.status === "paused" || old) && (
        <>
          <Banner
            kind="warn"
            title={`The upload stopped at ${megabytes(at)}`}
            actions={
              <Button size="sm" onClick={file.status === "paused" ? file.resume : onResumeOld}>
                Resume upload
              </Button>
            }
          >
            {file.status === "paused"
              ? `Wayside Table lost the connection. Resume upload continues from ${megabytes(at)}.`
              : `Choose ${name} again and Resume upload continues from ${megabytes(at)}.`}
          </Banner>
          {cancel}
        </>
      )}

      {file.status === "done" && <Sent name={file.name} />}
    </>
  );
}
