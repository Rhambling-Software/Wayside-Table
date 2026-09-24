/**
 * Yes, Maybe, No — the three answers, as three equal buttons (#730, lane 4;
 * from This week's "Are you in?", CAMP-1).
 *
 * The same control wherever the question is asked — "Are you in?", "Could you
 * make it?" (D50) and a time on a phone's vote (D29) — because it is the same
 * question with a different weight. The answer given is `aria-pressed`; the one
 * being saved carries the button's own busy state, so the person can see which
 * of the three is in flight.
 */

import { Button, Icon } from "../../ui/index.js";
import { ANSWER_WORDS } from "../../vocabulary.js";
import "./session.css";

export const PICKS = ["yes", "maybe", "no"];

export default function AnswerButtons({
  pick,
  saving = null,
  onPick,
  label,
  size,
  icons = true,
  nameFor,
  className,
}) {
  return (
    <div className={className ? `rsvp ${className}` : "rsvp"} role="group" aria-label={label}>
      {PICKS.map((key) => (
        <Button
          key={key}
          size={size}
          aria-pressed={pick === key}
          aria-label={nameFor ? nameFor(key) : undefined}
          busy={saving === key}
          onClick={() => onPick(key)}
        >
          {icons && <Icon name={key} />}
          {ANSWER_WORDS[key]}
        </Button>
      ))}
    </div>
  );
}
