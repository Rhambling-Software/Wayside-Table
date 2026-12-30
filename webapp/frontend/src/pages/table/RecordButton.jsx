/**
 * Start and Stop where the GM is (TB-008, IS-323, D35): in Table mode's bar,
 * and at the foot of the phone face (D34).
 *
 * The same gate as the session page's panel, from the same words
 * (`session/recording.js`):
 *
 * - **D10:** Start only on a session confirmed or being played; on any other
 *   there is no Start at all.
 * - **D123:** a confirmed session's Start waits for the campaign's window,
 *   saying "Recording opens at 6:30 PM CDT."
 * - It also waits, saying why, while the bot is recording another session or
 *   the campaign has no Discord server; and, with nothing to say, until the
 *   recorder has answered once (the bar says "Status unknown" beside it).
 * - While this session is being recorded there are two ways to stop (TB1):
 *   "Stop and end the session" marks it played, as the session page's Stop
 *   does by default (SE-040); "Pause for a break" stops the recording and
 *   says so on the shared screen (#1555).
 */

import { Button, Icon } from "../../ui/index.js";
import { reasonText } from "../../hooks/useCampaignAi.js";
import { RECORDABLE, opensAt, opensSentence, otherSentence, useWhenPassed } from "../session/recording.js";

/** Why Start waits, in a sentence, or null if it does not. */
export function startHeld({ rec, session, campaign, ai }) {
  if (ai?.recording) return reasonText(ai.recording);
  if (campaign && !campaign.guild_id) return "This campaign has no Discord server set up.";
  if (rec.other) return `${otherSentence(rec.other, campaign?.name ?? null)}.`;
  const opens = opensAt(session, campaign);
  if (opens != null) return opensSentence(opens);
  return null;
}

/** Wording part "af" (proposed): the two ways to stop at the table. */
export const STOP_WORDS = { end: "Stop and end the session", pause: "Pause for a break", resume: "End the break" };

export function RecordButton({ rec, session, campaign, ai = { on: true }, actions, size = "sm", block = false }) {
  const opens = opensAt(session, campaign);
  useWhenPassed(opens);

  if (rec.isLive) {
    // Two ways to stop at the table (TB1, owner, 2026-11-11): the end of the
    // evening marks the session played; a break only stops the recording, so
    // Start works again afterwards (a played session can't be recorded, D10).
    return (
      <span className="rec-stops">
        <Button
          size={size}
          block={block}
          className="btn--stop"
          busy={actions.busy === "stop"}
          onClick={() => actions.stop({ end: true })}
        >
          <Icon name="record" /> {STOP_WORDS.end}
        </Button>
        <Button
          size={size}
          block={block}
          variant="ghost"
          disabled={actions.busy === "stop"}
          onClick={() => actions.stop({ pause: true })}
        >
          {STOP_WORDS.pause}
        </Button>
      </span>
    );
  }
  // With the campaign's AI features off there is no Start (#1857).
  if (!ai.on || !RECORDABLE.has(session.status)) return null;
  const why = startHeld({ rec, session, campaign, ai });
  return (
    <Button
      size={size}
      block={block}
      busy={actions.busy === "start"}
      disabled={!rec.known}
      why={why ?? undefined}
      onClick={actions.start}
    >
      <Icon name="record" /> Start recording
    </Button>
  );
}
