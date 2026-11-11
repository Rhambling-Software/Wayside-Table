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
 * - Stop is there whenever this session is being recorded, and it ends the
 *   session too (marks it played), as the session page's Stop does by default
 *   (SE-040): at the table, the usual stop is the end of the evening.
 */

import { Button, Icon } from "../../ui/index.js";
import { RECORDABLE, opensAt, opensSentence, otherSentence, useWhenPassed } from "../session/recording.js";

/** Why Start waits, in a sentence, or null if it does not. */
export function startHeld({ rec, session, campaign }) {
  if (campaign && !campaign.guild_id) return "No Discord server is set up for this campaign.";
  if (rec.other) return `${otherSentence(rec.other, campaign?.name ?? null)}.`;
  const opens = opensAt(session, campaign);
  if (opens != null) return opensSentence(opens);
  return null;
}

export function RecordButton({ rec, session, campaign, actions, size = "sm", block = false }) {
  const opens = opensAt(session, campaign);
  useWhenPassed(opens);

  if (rec.isLive) {
    return (
      <Button
        size={size}
        block={block}
        className="btn--stop"
        busy={actions.busy === "stop"}
        onClick={() => actions.stop({ end: true })}
      >
        <Icon name="record" /> Stop recording
      </Button>
    );
  }
  if (!RECORDABLE.has(session.status)) return null;
  const why = startHeld({ rec, session, campaign });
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
