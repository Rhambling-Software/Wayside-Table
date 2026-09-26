/**
 * The stage (TB-032, TB-034, TB-037 to TB-042, IS-008; the drawing's
 * `spotlight`).
 *
 * One card, large, above the shelf: where it is ("1 of 3 in The coast
 * road"), ‹ › to step through the scene on show and × to clear it, the title
 * with its pronouns (IS-235), whether the players can see it, what it says,
 * **Show the table** and **Next card**, and the card's own notes for tonight.
 * The board's card never moves; the stage is a view of it.
 *
 * Cleared, it says how to fill it rather than disappearing, so the space the
 * GM's eye goes to at the table is always there.
 */

import { Button, Icon } from "../../ui/index.js";
import { CardFace } from "./CardFace.jsx";
import { TonightNotes } from "./TonightNotes.jsx";
import { displayTitle, kindOf, pronounsOf } from "./cardKinds.js";

export function Stage({ card, position, total, sceneName, statLabel, onPrev, onNext, onClear, onReveal, onSaveNotes }) {
  if (!card) {
    return (
      <section className="spot spot--empty" aria-label="The stage">
        <span className="label">
          <Icon name="spotlight" /> Spotlight
        </span>
        <p className="faint" style={{ margin: 0 }}>
          Nothing on stage. Press a card’s number, or its spotlight.
        </p>
      </section>
    );
  }

  const title = displayTitle(card);
  const pronouns = pronounsOf(card);
  // `position` is 0 when the card on stage is outside the scene on show: it
  // stays on stage, but there is no place in the scene to count.
  const where =
    position > 0 && total > 0 ? `${position} of ${total}${sceneName ? ` in ${sceneName}` : ""}` : null;
  const many = total > 1;

  return (
    <section className="spot" aria-label="The stage">
      <div className="spot__top">
        <span className="label">
          <Icon name="spotlight" /> Spotlight {where && <span className="faint">· {where}</span>}
        </span>
        <span className="grow" />
        {many && (
          <>
            <Button size="sm" aria-label="Previous card" onClick={onPrev}>
              ‹
            </Button>
            <Button size="sm" aria-label="Next card" onClick={onNext}>
              ›
            </Button>
          </>
        )}
        <Button size="sm" variant="ghost" aria-label="Clear the stage" onClick={onClear}>
          <Icon name="close" />
        </Button>
      </div>
      <h2 className="spot__title">
        {title}
        {pronouns && (
          <>
            {" "}
            <span className="tc__pron">{pronouns}</span>
          </>
        )}
      </h2>
      <span className={card.revealed ? "tag tag--on" : "tag"}>
        {kindOf(card)} · {card.revealed ? "Shown to the players" : "Hidden from players"}
      </span>
      <div className="spot__body tc__body">
        <CardFace card={card} stage statLabel={statLabel} />
      </div>
      <div className="spot__actions">
        <Button variant="primary" size="lg" onClick={() => onReveal(card)}>
          <Icon name="reveal" /> Show the table
        </Button>
        {many && (
          <Button size="lg" onClick={onNext}>
            <Icon name="spotlight" /> Next card
          </Button>
        )}
      </div>
      <label className="spot__notes" htmlFor="stage-notes">
        <span className="label">
          <Icon name="note" /> Tonight’s notes on {title}
        </span>
        <TonightNotes id="stage-notes" key={card.id} card={card} onSaveNotes={onSaveNotes} rows={2} />
      </label>
    </section>
  );
}
