/**
 * The recording panel on the session page (TABLE-4; the drawing's `recPanel`;
 * lane 5, #731).
 *
 * D35 keeps the full panel here, where there is room — who is speaking, a
 * track falling behind, the other session the bot is already busy with —
 * while Table mode's bar carries Start and Stop. Both read `recording.js`, so
 * they agree about what is happening and say it the same way.
 *
 * Top to bottom, as drawn:
 *
 *   ● Recording 1:42:17        [Stop]               the state, in a word (SE-029, SE-030)
 *   Not recording              [Start recording]
 *   Status unknown             [Start recording, off] until the recorder answers (SE-031)
 *   the warnings: the connection lost (SE-032, IS-001), a start that failed
 *   (SE-039), the bot busy elsewhere (SE-033), a track behind (SE-035), the
 *   announcement nobody heard (D171)
 *   what to do first: join a voice channel; or that there is no Discord server
 *   who is speaking, and for how long (SE-036, SE-037), or nobody yet (SE-038)
 *   End the session when I stop   on by default (SE-040)
 *
 * **D10** is the session page's: this is mounted only on a confirmed session
 * or one being played. **D123** is here: a confirmed session's Start waits
 * for the campaign's start window, and says when it opens. **D116**: a start
 * makes the session in progress, so the page is asked to re-read it.
 *
 * GM-only, because every endpoint behind it is.
 */

import { useEffect, useRef, useState } from "react";
import { Banner, Button, Choices, Chip, Icon, PersonDisc, Toggle } from "../../ui/index.js";
import { fetchCampaign } from "../../api/campaigns.js";
import AiNeeds from "../../components/AiNeeds.jsx";
import { useSeconds } from "../../shell/usePoll.js";
import {
  RECORDABLE,
  behindBy,
  minutesAgo,
  opensAt,
  opensSentence,
  otherSentence,
  speech,
  tracksOf,
  useRecording,
  useRecordingActions,
  useWhenPassed,
} from "./recording.js";
import { sessionLabel } from "../../vocabulary.js";
import { RecWord } from "./RecWord.jsx";
import { FilePart, MicPart, Sent, useEndHere, useFollowElsewhere, useRoomStatus } from "./RoomRecording.jsx";
import { ACCEPT, leftOpen } from "./roomRecording.js";
import { useFileUpload } from "./useFileUpload.js";
import { useRoomRecorder } from "./useRoomRecorder.js";
import "./RecordingPanel.css";

/** The campaign, for its Discord server and its start window; a failure is "not known". */
function useCampaign(campaignId) {
  const [got, setGot] = useState({ id: null, campaign: null });
  useEffect(() => {
    if (!campaignId) return undefined;
    let gone = false;
    fetchCampaign(campaignId)
      .then((c) => !gone && setGot({ id: campaignId, campaign: c }))
      .catch(() => {});
    return () => {
      gone = true;
    };
  }, [campaignId]);
  return got.id === campaignId ? got.campaign : null;
}

/** "Showing the last reading, from 2 minutes ago", its age in whole minutes. */
function LastReading({ at }) {
  const now = useSeconds();
  return <>Showing the last reading, from {minutesAgo(at, now * 1000)}.</>;
}

/** Where to record from (#1541, IS-015): Discord, this device's microphone, or a file. */
function sourceOptions(noDiscord) {
  return [
    {
      value: "discord",
      title: "Discord voice",
      description: noDiscord
        ? "No Discord server is set up for this campaign."
        : "The bot joins your voice channel and keeps each speaker apart.",
      disabled: noDiscord,
    },
    {
      value: "mic",
      title: "This device’s microphone",
      description: "One microphone for the room. Voices are told apart afterwards, and you name them in the review.",
    },
    {
      value: "file",
      title: "A recording you already have",
      description: "Upload a file recorded somewhere else. It can be an .mp3, .m4a or .wav.",
    },
  ];
}

export default function RecordingPanel({ session, onChanged, routed, onRoomBusy, needs = null }) {
  const sessionId = session.id;
  const campaign = useCampaign(session.campaign_id);
  const rec = useRecording(sessionId, { onFlip: onChanged });
  const actions = useRecordingActions(sessionId, { onChanged });
  // On by default (SE-040): the usual stop is the end of the evening.
  const [end, setEnd] = useState(true);

  // Recording the room (#1541): this device's microphone, or a file.
  const { room, holder, refresh } = useRoomStatus(sessionId);
  const mic = useRoomRecorder(sessionId, { onChanged, onSettled: refresh, label: sessionLabel(session) });
  const file = useFileUpload(sessionId, { onChanged, onSettled: refresh, endSession: RECORDABLE.has(session.status) });
  const [chosen, setChosen] = useState(null);
  const picker = useRef(null);
  const resuming = useRef(null);

  const opens = opensAt(session, campaign);
  useWhenPassed(opens);
  const noDiscord = Boolean(campaign) && !campaign.guild_id;
  const waitFor = opens != null ? opensSentence(opens) : null;
  const blocked = !rec.known || noDiscord || Boolean(rec.other) || waitFor != null;
  const nobody = rec.isLive && rec.speakers.length === 0 && rec.waiting.length === 0;
  const worst = rec.lagging.reduce((m, s) => Math.max(m, rec.elapsed - s.track_seconds), 0);

  const left = leftOpen(room, session, holder);
  useFollowElsewhere(left, mic, refresh);
  const roomBusy = mic.active || file.active || mic.status === "starting";
  const source =
    mic.active || mic.status === "starting"
      ? "mic"
      : file.status !== "idle"
        ? "file"
        : left
          ? left.last.kind
          : (chosen ?? (noDiscord ? "mic" : "discord"));
  const roomInProgress = roomBusy || Boolean(left?.open);
  useEffect(() => {
    onRoomBusy?.(roomInProgress);
  }, [roomInProgress, onRoomBusy]);
  const sent =
    mic.status === "done" ||
    (session.recording_source === "room" && !roomBusy && file.status === "idle" && !left);
  const showChooser =
    !rec.isLive && !rec.other && !sent && !roomBusy && !left && file.status === "idle";

  const { ending, endHere, banner: endProblem } = useEndHere(sessionId, left, { endSession: end, onChanged, refresh });

  const chooseFile = (ev) => {
    const f = ev.target.files?.[0];
    const existing = resuming.current;
    resuming.current = null;
    ev.target.value = "";
    if (f) file.choose(f, existing);
  };
  const openPicker = (existing = null) => {
    resuming.current = existing;
    picker.current?.click();
  };

  const chooser = showChooser && (
    <Choices
      className="recp__src"
      legend="Record from"
      name="record-from"
      options={sourceOptions(noDiscord)}
      value={source}
      onChange={setChosen}
    />
  );

  // Recording can't be used now (#1857). What has begun goes on, and can be
  // ended or picked up again.
  if (needs && !rec.isLive && !sent && !roomBusy && !left && file.status === "idle") {
    return (
      <div className="recp">
        <div className="recp__head">
          <RecWord rec={rec} />
          <span className="grow" />
          <Button variant="primary" disabled>
            <Icon name="record" /> Start recording
          </Button>
        </div>
        <AiNeeds reason={needs} className="recp__line" />
      </div>
    );
  }

  if (!rec.isLive && (sent || source !== "discord")) {
    return (
      <div className="recp">
        {chooser}
        {sent ? (
          <Sent />
        ) : source === "mic" ? (
          <MicPart
            mic={mic}
            left={left?.last.kind === "mic" ? left : null}
            end={end}
            ending={ending}
            onEndHere={endHere}
            routed={routed}
          />
        ) : (
          <FilePart
            file={file}
            left={left?.last.kind === "file" ? left : null}
            onChoose={() => openPicker()}
            onResumeOld={() => openPicker(left?.last)}
          />
        )}
        {endProblem}
        <input
          ref={picker}
          type="file"
          accept={ACCEPT}
          hidden
          tabIndex={-1}
          aria-label="Choose a recording"
          onChange={chooseFile}
        />
        {source === "mic" && !sent && !(left?.elsewhere && !mic.active) && (
          <Toggle
            className="recp__end-toggle"
            label="End the session when I stop"
            hint="Marks it played and starts the transcript."
            checked={end}
            onChange={setEnd}
          />
        )}
      </div>
    );
  }

  return (
    <div className="recp">
      {chooser}
      <div className="recp__head">
        <RecWord rec={rec} />
        <span className="grow" />
        {rec.isLive ? (
          <Button className="btn--stop" busy={actions.busy === "stop"} onClick={() => actions.stop({ end })}>
            <Icon name="record" /> Stop recording
          </Button>
        ) : (
          <Button
            variant="primary"
            busy={actions.busy === "start"}
            // The reason is on the page for every other hold; the window's
            // is said beside the button, because it is the one that ends.
            disabled={blocked && waitFor == null}
            why={waitFor ?? undefined}
            onClick={actions.start}
          >
            <Icon name="record" /> Start recording
          </Button>
        )}
      </div>

      {/* D149, D222: offered only while Start is refused for being early — the
          one place outside Settings this is offered. It opens the section in
          Settings, where the result and the kept runs live, rather than
          running its own copy of the flow here. */}
      {waitFor != null && !rec.isLive && !rec.other && routed && (
        <div className="row-wrap recp__line">
          <Button
            variant="ghost"
            size="sm"
            {...routed(`/campaigns/${session.campaign_id}/settings/recording#testbot`)}
          >
            Test the bot <span aria-hidden="true">›</span>
          </Button>
        </div>
      )}

      {!rec.known && (
        <p className="form__hint recp__line">
          Wayside Table hasn’t heard from the recorder yet. This message clears when it answers.
        </p>
      )}

      {rec.lost && rec.known && (
        <Banner kind="warn" title="Wayside Table lost the connection and is retrying">
          <LastReading at={rec.lastGoodAt} /> This page lost its connection to the recorder. Stopping it here may not
          work until the connection is back.
        </Banner>
      )}

      {actions.problem && (
        <Banner
          kind="warn"
          title={actions.problem.title}
          actions={
            actions.problem.retry ? (
              <Button size="sm" onClick={actions.retry}>
                Try again
              </Button>
            ) : undefined
          }
        >
          {actions.problem.text}
        </Banner>
      )}

      {rec.known && !rec.isLive && !blocked && !actions.problem && (
        <p className="form__hint recp__line">
          <Icon name="warning" /> Join a voice channel in Discord first; the bot follows you in.
        </p>
      )}

      {rec.other && (
        <Banner kind="warn" title={otherSentence(rec.other, campaign?.name ?? null)}>
          The bot can record only 1 session at a time.
        </Banner>
      )}

      {rec.unannounced && (
        <Banner kind="warn" title="Recording, but the bot couldn’t post the announcement">
          Tell the table it’s being recorded.
        </Banner>
      )}

      {rec.reconnecting && (
        <Banner kind="warn" title="The bot lost the voice channel">
          It’s trying to get back in. Nothing said until then is recorded. If it can’t get back within 15 minutes, the
          recording ends and what it has is kept.
        </Banner>
      )}

      {rec.notSaving && (
        <Banner kind="warn" title="The recording isn’t being saved">
          The bot can’t write the audio to the server’s disk, which may be full. It keeps trying, and what it saved so
          far is kept. Tell whoever runs this Wayside Table server.
        </Banner>
      )}

      {rec.garbled && (
        <Banner kind="warn" title="The audio isn’t coming through clearly">
          The bot couldn’t decode most of the last minute, so the transcript will be poor. Stop, then run Test the
          bot before starting again.
        </Banner>
      )}

      {rec.lagging.length > 0 && (
        <Banner kind="warn" title={`${tracksOf(rec.lagging)} ${rec.lagging.length === 1 ? "is" : "are"} falling behind`}>
          About {behindBy(worst)} behind the others. The recording is still good, but their lines may appear late in
          the transcript.
        </Banner>
      )}

      {nobody && <p className="muted recp__line">No audio captured yet. The bot is waiting for speakers.</p>}

      {rec.isLive && !nobody && (
        <ul className="recp__who" aria-label="Who is being recorded">
          {rec.speakers.map((s, i) => {
            const behind = rec.lagging.includes(s);
            const left = s.in_channel === false;
            return (
              <li key={s.user_id ?? i} className={left ? "recp__quiet" : undefined}>
                <PersonDisc initial={(s.display_name || "?").charAt(0)} off={left} />
                <span className="recp__n">
                  {s.display_name}
                  {behind && (
                    <>
                      {" "}
                      <Chip kind="warn">behind</Chip>
                    </>
                  )}
                </span>
                <span className="recp__end">
                  <span className="dot dot--yes" aria-hidden="true" />
                  {speech(s.seconds_captured)}
                  {left ? ", then left" : ""}
                </span>
              </li>
            );
          })}
          {rec.waiting.map((m, i) => (
            <li key={m.user_id ?? `w${i}`} className="recp__quiet">
              <PersonDisc initial={(m.display_name || "?").charAt(0)} off />
              <span className="recp__n">{m.display_name}</span>
              <span className="recp__end">
                <span className="dot dot--none" aria-hidden="true" />
                in the channel, nothing heard yet
              </span>
            </li>
          ))}
        </ul>
      )}

      <Toggle
        className="recp__end-toggle"
        label="End the session when I stop"
        hint="Marks it played and starts the transcript."
        checked={end}
        onChange={setEnd}
      />
    </div>
  );
}
