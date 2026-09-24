/**
 * The vote on a desktop (SESS-1; `CA-207`, `IS-010`): times across, people
 * down, and the reader's own row the only one they can touch.
 *
 * A real table, because it is one — a screen reader can say "Tue, Sep 23,
 * Marcus, No" without being told the shape by hand. Every cell says a **word**
 * beside its dot (`SE-123`); four rows of bare coloured dots was the drawing's
 * own first fault. Not answering is "—", and the key says that is not a no.
 *
 * The reader's cells cycle — → Yes → Maybe → No → — (`SE-122`). Only the cell
 * being saved waits (`CA-208`); the rest of the row can still be changed. A
 * cell whose answer did not save keeps the answer it had and carries a mark,
 * and the banner under the grid names the time and sends *that* answer again,
 * not whatever the cell shows now (`CA-212`, `SE-128`).
 */

import { Button, Icon, PersonDisc } from "../../ui/index.js";
import { ANSWER_WORDS } from "../../vocabulary.js";
import { slotDay, slotName, slotTime, tableDayIfOther } from "./sessionText.js";

const WORD = { ...ANSWER_WORDS, none: "—" };
const SAID = { ...ANSWER_WORDS, none: "Not answered" };

/** The heading of one time: its date, its time and zone, and what the table calls it. */
export function SlotWhen({ slot, tableZone, star = false, dayClass, timeClass, awayClass }) {
  const away = tableDayIfOther(slot.proposed_time, tableZone);
  return (
    <>
      <span className={dayClass}>
        {slotDay(slot.proposed_time)}
        {star && (
          <span className="vg__star">
            {" "}
            <Icon name="good" />
            <span className="sr-only">Ahead so far</span>
          </span>
        )}
      </span>
      <span className={timeClass}>{slotTime(slot.proposed_time)}</span>
      {away && <span className={awayClass}>{away} for the table</span>}
    </>
  );
}

/** Who usually can't make a time, written out: a tooltip is no use on a phone. */
export function ClashLine({ names }) {
  if (!names?.length) return null;
  return (
    <>
      <Icon name="warning" /> {names.join(", ")} usually can’t
    </>
  );
}

/**
 * One key for everything the grid uses (`SE-129`): what each answer is worth,
 * what "not answered" means, which row is yours, and what the star says.
 */
export function Legend({ anyAhead, mine }) {
  return (
    <p className="vg-legend">
      <span>
        <span className="dot dot--yes" aria-hidden="true" />
        Yes, 2 points
      </span>
      <span>
        <span className="dot dot--maybe" aria-hidden="true" />
        Maybe, 1
      </span>
      <span>
        <span className="dot dot--no" aria-hidden="true" />
        No
      </span>
      <span>
        <span className="dot dot--none" aria-hidden="true" />— not answered, which is not a no
      </span>
      {mine && (
        <span>
          <span className="faint">(you)</span> your row: tap a cell to change it
        </span>
      )}
      <span>
        <Icon name="good" /> {anyAhead ? "ahead so far" : "appears once a time is ahead"}
      </span>
    </p>
  );
}

export default function VoteGrid({
  vote,
  me,
  isGm,
  clashes,
  tableZone,
  saving,
  failed,
  onCycle,
  onRemove,
}) {
  const { slots, people, ahead, scores } = vote;
  const removable = isGm && slots.length > 2;

  return (
    <div className="vg-wrap">
      <table className="vg">
        <thead>
          <tr>
            <th className="vg__corner" scope="col">
              <span className="sr-only">Who</span>
            </th>
            {slots.map((slot) => (
              <th
                key={slot.id}
                scope="col"
                className={ahead.has(slot.id) ? "vg__slot vg__slot--best" : "vg__slot"}
              >
                <SlotWhen
                  slot={slot}
                  tableZone={tableZone}
                  star={ahead.has(slot.id)}
                  dayClass="vg__d"
                  timeClass="vg__t"
                  awayClass="vg__away"
                />
                <span className="vg__score">
                  {scores.get(slot.id)} <abbr title="two for a yes, one for a maybe">pts</abbr>
                </span>
                {clashes[slot.id]?.length > 0 && (
                  <span className="vg__clash">
                    <ClashLine names={clashes[slot.id]} />
                  </span>
                )}
                {removable && (
                  <span className="vg__rm">
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label={`Remove ${slotName(slot.proposed_time)}`}
                      onClick={() => onRemove(slot)}
                    >
                      Remove
                    </Button>
                  </span>
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {people.map((p, i) => {
            const you = p.user_id === me && p.role !== "gm";
            return (
              <tr key={p.user_id}>
                <th className="vg__who" scope="row">
                  <PersonDisc
                    initial={(p.character_name || p.display_name || "?").trim().charAt(0).toUpperCase()}
                    gm={p.role === "gm"}
                    pc={(i % 6) + 1}
                  />
                  {p.display_name}
                  {you && <span className="faint"> (you)</span>}
                </th>
                {slots.map((slot) => {
                  const said = vote.answerOf(slot.id, p.user_id);
                  if (!you) {
                    return (
                      <td key={slot.id} className={`vg__cell vg__cell--${said}`}>
                        <span className="vg__said">
                          <span className={`dot dot--${said}`} aria-hidden="true" />
                          {said === "none" ? (
                            <>
                              <span aria-hidden="true">—</span>
                              <span className="sr-only">Not answered</span>
                            </>
                          ) : (
                            WORD[said]
                          )}
                        </span>
                      </td>
                    );
                  }
                  const busy = slot.id in saving;
                  const bad = failed?.slotId === slot.id;
                  return (
                    <td
                      key={slot.id}
                      className={`vg__cell vg__cell--mine vg__cell--${said}${bad ? " vg__cell--failed" : ""}`}
                    >
                      <button
                        type="button"
                        className="vg__btn"
                        aria-label={
                          busy
                            ? `Saving your answer for ${slotName(slot.proposed_time)}`
                            : `${SAID[said]} for ${slotName(slot.proposed_time)}`
                        }
                        aria-busy={busy || undefined}
                        onClick={() => {
                          if (!busy) onCycle(slot, said);
                        }}
                      >
                        {busy ? (
                          <>
                            <span className="spin" aria-hidden="true" />
                            Saving
                          </>
                        ) : (
                          <>
                            <span className={`dot dot--${said}`} aria-hidden="true" />
                            <span>{WORD[said]}</span>
                          </>
                        )}
                      </button>
                      {bad && (
                        <span className="vg__fail">
                          <Icon name="warning" />
                          <span className="sr-only">Not saved</span>
                        </span>
                      )}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
