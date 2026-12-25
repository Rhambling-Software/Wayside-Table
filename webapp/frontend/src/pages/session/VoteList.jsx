/**
 * The vote on a phone (D29): the same times, turned ninety degrees.
 *
 * One time per row, the reader's own answer inline and full-size, and everyone
 * else's collapsed to a tally — because on a phone the task is "answer for
 * each time", and the other people are context. The tally is three dots with
 * their counts, and says the words to a screen reader. Who usually can't make
 * a time is written out, since a phone has no hover.
 *
 * Drawn beside the grid, not instead of it: the page's container query shows
 * one or the other by the width the vote has, not by a `phone` prop.
 */

import { Chip, Icon } from "../../ui/index.js";
import AnswerButtons from "../../components/session/AnswerButtons.jsx";
import { ANSWER_WORDS } from "../../vocabulary.js";
import { ClashLine } from "./VoteGrid.jsx";
import { slotDay, slotName, slotTime, tableDayIfOther } from "./sessionText.js";

export default function VoteList({ vote, clashes, tableZone, me, saving, failed, onPick }) {
  const { slots, ahead } = vote;
  return (
    <ul className="vl">
      {slots.map((slot) => {
        const t = vote.tally(slot.id);
        const mine = vote.mine ? vote.answerOf(slot.id, me) : null;
        const away = tableDayIfOther(slot.proposed_time, tableZone);
        const name = slotName(slot.proposed_time);
        return (
          <li key={slot.id} className={ahead.has(slot.id) ? "vl__row vl__row--best" : "vl__row"}>
            <div className="vl__when">
              <b>{slotDay(slot.proposed_time)}</b>
              <span>{slotTime(slot.proposed_time)}</span>
              {away && <span className="vl__away">{away} for the table</span>}
              {ahead.has(slot.id) && (
                <Chip kind="on" icon="good">
                  Ahead so far
                </Chip>
              )}
            </div>
            <div className="vl__tally">
              <span aria-hidden="true" className="vl__dots">
                <span className="dot dot--yes" />
                {t.yes} · <span className="dot dot--maybe" />
                {t.maybe} · <span className="dot dot--no" />
                {t.no}
              </span>
              <span className="sr-only">
                {t.yes} yes, {t.maybe} maybe, {t.no} no
              </span>
              {clashes[slot.id]?.length > 0 && (
                <span className="vl__clash">
                  <ClashLine names={clashes[slot.id]} />
                </span>
              )}
            </div>
            {failed?.slotId === slot.id && (
              <p className="vl__fail" role="alert">
                <Icon name="warning" /> Wayside Table couldn’t save your answer. It still shows what it was.
              </p>
            )}
            {vote.mine && (
              <AnswerButtons
                className="vl__mine"
                size="sm"
                icons={false}
                label={`Your answer for ${name}`}
                pick={mine === "none" ? null : mine}
                saving={slot.id in saving ? (saving[slot.id] ?? mine) : null}
                nameFor={(key) => `${ANSWER_WORDS[key]} for ${name}`}
                onPick={(key) => onPick(slot, key === mine ? null : key)}
              />
            )}
          </li>
        );
      })}
    </ul>
  );
}
