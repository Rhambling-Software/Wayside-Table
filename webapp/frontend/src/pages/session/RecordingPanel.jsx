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
 *   (SE-039), the bot busy elsewhere (SE-033), a track behind (SE-035)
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

import { useEffect, useState } from "react";
import { Banner, Button, Chip, Icon, PersonDisc, Toggle } from "../../ui/index.js";
import { fetchCampaign } from "../../api/campaigns.js";
import { hms, useSeconds } from "../../shell/usePoll.js";
import {
  behindBy,
  minutesAgo,
  opensAt,
  opensSentence,
  otherSentence,
  speech,
  tracksOf,
  useRecording,
  useRecordingActions,
} from "./recording.js";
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

/** Re-render once `at` has passed, so a held Start lets go on time. */
function useWhenPassed(at) {
  const [, setTick] = useState(0);
  useEffect(() => {
    if (at == null) return undefined;
    const wait = Math.max(0, at - Date.now()) + 250;
    // setTimeout's ceiling is ~24.8 days; a window further off re-checks then.
    const timer = setTimeout(() => setTick((n) => n + 1), Math.min(wait, 2 ** 31 - 1));
    return () => clearTimeout(timer);
  }, [at]);
}

export function RecClock({ since }) {
  const now = useSeconds();
  return <span className="clock">{hms(now * 1000 - since)}</span>;
}

/** "● Recording 1:42:17", "Not recording", "Status unknown" — a dot, and always a word (SE-030). */
export function RecWord({ rec }) {
  if (rec.isLive) {
    return (
      <>
        <span className="rec">
          <span className="recdot recdot--live" aria-hidden="true" />
          Recording
        </span>
        {rec.since != null && <RecClock since={rec.since} />}
      </>
    );
  }
  return (
    <span className={rec.known ? "rec rec--idle" : "rec rec--unknown"}>
      <span className="recdot" aria-hidden="true" />
      {rec.known ? "Not recording" : "Status unknown"}
    </span>
  );
}

/** "Showing the last reading, from 2 minutes ago", its age in whole minutes. */
function LastReading({ at }) {
  const now = useSeconds();
  return <>Showing the last reading, from {minutesAgo(at, now * 1000)}.</>;
}

export default function RecordingPanel({ session, onChanged }) {
  const sessionId = session.id;
  const campaign = useCampaign(session.campaign_id);
  const rec = useRecording(sessionId, { onFlip: onChanged });
  const actions = useRecordingActions(sessionId, { onChanged });
  // On by default (SE-040): the usual stop is the end of the evening.
  const [end, setEnd] = useState(true);

  const opens = opensAt(session, campaign);
  useWhenPassed(opens);
  const noDiscord = Boolean(campaign) && !campaign.guild_id;
  const waitFor = opens != null ? opensSentence(opens) : null;
  const blocked = !rec.known || noDiscord || Boolean(rec.other) || waitFor != null;
  const nobody = rec.isLive && rec.speakers.length === 0 && rec.waiting.length === 0;
  const worst = rec.lagging.reduce((m, s) => Math.max(m, rec.elapsed - s.track_seconds), 0);

  return (
    <div className="recp">
      <div className="recp__head">
        <RecWord rec={rec} />
        <span className="grow" />
        {rec.isLive ? (
          <Button className="btn--stop" busy={actions.busy === "stop"} onClick={() => actions.stop({ end })}>
            <Icon name="record" /> Stop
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

      {!rec.known && (
        <p className="form__hint recp__line">
          Nothing has been heard from the recorder yet. This clears as soon as it answers.
        </p>
      )}

      {rec.lost && rec.known && (
        <Banner kind="warn" title="Connection lost — retrying">
          <LastReading at={rec.lastGoodAt} /> This page lost touch with the recorder; stopping it here may not
          work until it is back.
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

      {noDiscord && !rec.isLive && (
        <p className="form__hint recp__line">
          <Icon name="warning" /> <b>No Discord server is set up for this campaign.</b> The bot lives there.
        </p>
      )}

      {rec.other && (
        <Banner kind="warn" title={otherSentence(rec.other, campaign?.name ?? null)}>
          It can only record one at a time.
        </Banner>
      )}

      {rec.lagging.length > 0 && (
        <Banner kind="warn" title={`${tracksOf(rec.lagging)} ${rec.lagging.length === 1 ? "is" : "are"} falling behind`}>
          About {behindBy(worst)} behind the others. The recording is still good; their lines may land late in
          the transcript.
        </Banner>
      )}

      {nobody && <p className="muted recp__line">No audio captured yet — waiting for speakers.</p>}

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
