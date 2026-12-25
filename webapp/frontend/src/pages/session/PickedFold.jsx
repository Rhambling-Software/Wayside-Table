/**
 * How the time was picked (SE-116; the drawing's `pickedFold`; #730).
 *
 * The vote does not vanish once a time wins: folded under `## When`, every
 * time that was offered, with its points and how many answered, and the one
 * confirmed marked — in words, "Confirmed", beside the colour. Only for a
 * session whose time was voted on; one that was set or pencilled in had
 * nothing to pick between.
 *
 * Points are the vote's own (`vote.js`), so this counts exactly what the grid
 * counted while the vote was open.
 */

import { useEffect, useMemo, useState } from "react";
import { Chip, Icon, List, ListRow, useAsync } from "../../ui/index.js";
import { fetchVotes } from "../../api/sessions.js";
import { slotDay, slotTime } from "./sessionText.js";
import { readVote } from "./vote.js";

const points = (n) => `${n} ${n === 1 ? "point" : "points"}`;

export default function PickedFold({ session, members, me }) {
  const [votes, setVotes] = useState(null);
  const load = useAsync(fetchVotes);
  const { run } = load;
  useEffect(() => {
    run(session.id).then((v) => {
      if (v) setVotes(v);
    });
  }, [session.id, run]);

  const vote = useMemo(
    () => readVote({ session, members, votes: votes ?? [], me }),
    [session, members, votes, me],
  );
  const won = Date.parse(session.confirmed_time);
  const winner = vote.slots.find((s) => Date.parse(s.proposed_time) === won) ?? null;
  const answered = (slot) => {
    const t = vote.tally(slot.id);
    return t.yes + t.maybe + t.no;
  };
  const scored = votes != null;

  const sub = [
    `${vote.slots.length} ${vote.slots.length === 1 ? "time" : "times"} offered`,
    winner && scored ? `${slotDay(winner.proposed_time)} won with ${points(vote.scores.get(winner.id))}` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <details className="log picked">
      <summary>
        <span className="log__chev" aria-hidden="true">
          ›
        </span>
        <span className="log__sum">How the time was picked</span>
        <span className="log__sub">{sub}</span>
      </summary>
      <div className="log__body">
        {load.failed && votes == null && (
          <p className="form__hint">
            <Icon name="warning" /> Wayside Table couldn’t load the answers. The times are below.
          </p>
        )}
        <List>
          {vote.slots.map((s) => (
            <ListRow
              key={s.id}
              title={`${slotDay(s.proposed_time)}, ${slotTime(s.proposed_time)}`}
              sub={scored ? `${points(vote.scores.get(s.id))} · ${answered(s)} answered` : null}
              end={
                s === winner ? (
                  <Chip kind="on" icon="good">
                    Confirmed
                  </Chip>
                ) : null
              }
            />
          ))}
        </List>
      </div>
    </details>
  );
}
