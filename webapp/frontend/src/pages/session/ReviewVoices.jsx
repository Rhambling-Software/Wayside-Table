/**
 * Naming the voices (#1541, D392 to D396; lane 3 `voices`: `voicesPanel`,
 * `voiceCard` and the two confirmations).
 *
 * A recording from one microphone comes back as **voices**, not people. The
 * GM names each from 2 short clips, then Quest Board writes the summary
 * (D394: it waits). Nothing is suggested (D393). Two voices may be the same
 * person (naming both the same joins their lines), one may be noise, and one
 * that may be two people says so and leaves its lines to be named in the
 * transcript.
 *
 * GM-only, like the rest of the review. Shown while the voices are not named,
 * and again after "Name the voices again", which asks first and, once it has
 * been written, keeps the old summary in Versions (D51).
 */

import { useEffect, useRef, useState } from "react";
import { Banner, Button, Icon, Chip, Modal, useAsync } from "../../ui/index.js";
import { fetchVoices, saveVoices, voiceClipUrl, writeSummaryFromVoices } from "../../api/roomRecording.js";
import {
  clipTime,
  fromValue,
  joinedNote,
  namedCount,
  payload,
  severalHint,
  talkTime,
  toValue,
  unnamedQuestion,
  whoOptions,
} from "./voices.js";
import "./ReviewVoices.css";

function VoiceCard({ voice, voices, members, options, playing, onPlay, onPick, clipGone }) {
  const note = joinedNote(voice, voices, members);
  return (
    <li className={`vc${voice.may_be_several ? " vc--mixed" : ""}`}>
      <div className="vc__head">
        <b>Voice {voice.number}</b>
        <span className="faint">{talkTime(voice.seconds)} of talking</span>
        {voice.may_be_several && (
          <Chip kind="warn">
            <Icon name="warning" /> May be 2 people
          </Chip>
        )}
      </div>
      {(voice.clips ?? []).length === 0 && <p className="form__hint vc__line">Too short for a clip.</p>}
      <ul className="vc__clips">
        {(voice.clips ?? []).map((clip, i) => {
          const key = `${voice.number}-${i}`;
          const on = playing === key;
          const at = clipTime(clip.start);
          return (
            <li key={key}>
              <Button
                size="sm"
                variant="ghost"
                aria-label={`${on ? "Stop" : "Play"} Voice ${voice.number} at ${at}`}
                aria-pressed={on}
                onClick={() => onPlay(voice.number, i)}
              >
                {on ? "Stop" : "Play"}
              </Button>
              <span className="vc__t">{at}</span>
              <span className="vc__said">{clip.text}</span>
            </li>
          );
        })}
      </ul>
      {clipGone === voice.number && (
        <p className="form__hint vc__line">Quest Board no longer has this audio.</p>
      )}
      <select
        className="field vc__pick"
        aria-label={`Who is Voice ${voice.number}?`}
        value={toValue(voice)}
        onChange={(e) => onPick(voice.number, e.target.value)}
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
      {note && <p className="form__hint vc__line">{note}</p>}
      {voice.assignment === "several" && <p className="form__hint vc__line">{severalHint(voice.number)}</p>}
    </li>
  );
}

function VoicesPanel({ session, members, onWritten }) {
  const sessionId = session.id;
  const [loaded, setLoaded] = useState({ key: null, status: "busy", data: null });
  const [picks, setPicks] = useState({});
  const [asking, setAsking] = useState(false);
  const [playing, setPlaying] = useState(null);
  const [clipGone, setClipGone] = useState(null);
  const audio = useRef(null);

  // `tries` is bumped by Try again; a read that is not the current one is "busy".
  const [tries, setTries] = useState(0);
  const key = `${sessionId}:${tries}`;
  useEffect(() => {
    let gone = false;
    fetchVoices(sessionId).then(
      (data) => {
        if (gone) return;
        setLoaded({ key, status: "done", data });
        setPicks(Object.fromEntries((data.voices ?? []).map((v) => [v.number, toValue(v)])));
      },
      () => !gone && setLoaded({ key, status: "failed", data: null }),
    );
    return () => {
      gone = true;
    };
  }, [sessionId, key]);
  const load = () => setTries((n) => n + 1);

  const save = useAsync(async (voices) => saveVoices(sessionId, payload(voices)));
  const write = useAsync(async (voices) => {
    await writeSummaryFromVoices(sessionId, payload(voices));
    await onWritten();
    return true;
  });

  const stopAudio = () => {
    audio.current?.pause?.();
    setPlaying(null);
  };
  useEffect(() => stopAudio, []);

  const play = (number, i) => {
    const key = `${number}-${i}`;
    const el = audio.current;
    if (!el) return;
    setClipGone(null);
    if (playing === key) {
      stopAudio();
      return;
    }
    el.src = voiceClipUrl(sessionId, number, i);
    setPlaying(key);
    const started = el.play?.();
    if (started?.catch) started.catch(() => setPlaying((p) => (p === key ? null : p)));
  };

  if (loaded.key !== key) return <p className="muted" role="status">Loading the voices…</p>;
  if (loaded.status === "failed") {
    return (
      <Banner
        kind="warn"
        title="Quest Board couldn’t load the voices"
        actions={
          <Button size="sm" onClick={load}>
            Try again
          </Button>
        }
      >
        The rest of the page is fine.
      </Banner>
    );
  }

  const options = whoOptions(members);
  const voices = (loaded.data.voices ?? []).map((v) => ({ ...v, ...fromValue(picks[v.number]) }));
  const question = unnamedQuestion(voices);
  const canWrite = loaded.data.can_write !== false;
  const go = () => {
    setAsking(false);
    write.run(voices);
  };

  return (
    <div className="voices">
      <div className="spread">
        <h3 className="voices__h">
          <Icon name="members" /> Name the voices
        </h3>
        <span className="faint">{namedCount(voices)}</span>
      </div>
      <p className="form__hint voices__lead">
        Quest Board found {voices.length} {voices.length === 1 ? "voice" : "voices"} in the recording. It writes the
        summary once you’ve named them.
      </p>
      <ul className="vc__list">
        {voices.map((v) => (
          <VoiceCard
            key={v.number}
            voice={v}
            voices={voices}
            members={members}
            options={options}
            playing={playing}
            clipGone={clipGone}
            onPlay={play}
            onPick={(number, value) => {
              save.reset();
              setPicks((p) => ({ ...p, [number]: value }));
            }}
          />
        ))}
      </ul>
      <audio
        ref={audio}
        preload="none"
        onEnded={() => setPlaying(null)}
        onError={() => {
          const n = Number(String(playing ?? "").split("-")[0]);
          setPlaying(null);
          if (n) setClipGone(n);
        }}
      >
        <track kind="captions" />
      </audio>

      {write.failed && (
        <Banner
          kind="warn"
          title="Quest Board couldn’t write the summary"
          actions={
            <Button size="sm" onClick={write.retry}>
              Try again
            </Button>
          }
        >
          {write.error?.status === 409 && write.error?.message ? write.error.message : "Your names are still here. Try again."}
        </Banner>
      )}
      {save.failed && (
        <Banner kind="warn" title="Quest Board couldn’t save the names">
          Your names are still here. Try again.
        </Banner>
      )}

      <div className="form__acts">
        <Button
          variant="primary"
          busy={write.busy || write.status === "done"}
          why={canWrite ? undefined : "Quest Board is writing the summary."}
          onClick={() => (question ? setAsking(true) : write.run(voices))}
        >
          Write the summary
        </Button>
        <Button variant="ghost" busy={save.busy} onClick={() => save.run(voices)}>
          Save for later
        </Button>
        {save.status === "done" && (
          <span className="faint" role="status">
            Saved
          </span>
        )}
      </div>

      {question && (
        <Modal
          open={asking}
          onClose={() => setAsking(false)}
          title={question.title}
          actions={
            <>
              <Button onClick={() => setAsking(false)}>Cancel</Button>
              <Button variant="primary" onClick={go}>
                Write the summary
              </Button>
            </>
          }
        >
          <p className="voices__ask">{question.body}</p>
        </Modal>
      )}
    </div>
  );
}

export default function ReviewVoices({ session, members, onChanged }) {
  const [again, setAgain] = useState(false);
  const [asking, setAsking] = useState(false);
  if (session.recording_source !== "room") return null;
  const status = session.audio_processing_status;
  if (status === "processing" || status === "failed" || status === "trashed" || status === "approved") return null;
  if (!(session.transcript ?? "").trim()) return null;
  const named = Boolean(session.voices_named_at);
  const approved = Boolean(session.content_approved_at);

  if (named && !again) {
    if (approved) return null;
    return (
      <>
        <div className="row-wrap sess-rev__acts">
          <Button onClick={() => setAsking(true)}>Name the voices again</Button>
        </div>
        <Modal
          open={asking}
          onClose={() => setAsking(false)}
          title="Name the voices again?"
          actions={
            <>
              <Button onClick={() => setAsking(false)}>Cancel</Button>
              <Button
                variant="primary"
                onClick={() => {
                  setAsking(false);
                  setAgain(true);
                }}
              >
                Name the voices again
              </Button>
            </>
          }
        >
          <p className="voices__ask">
            Quest Board writes a new summary with the names you choose. The current summary stays in Versions, and
            you can put it back.
          </p>
        </Modal>
      </>
    );
  }
  return (
    <VoicesPanel
      session={session}
      members={members}
      onWritten={async () => {
        await onChanged?.();
        setAgain(false);
      }}
    />
  );
}
