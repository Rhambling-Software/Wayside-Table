/**
 * The GM's table on a phone (D34, IS-322, TB-070; the drawing's
 * `tableGMPhone`).
 *
 * Not a squashed board: the four things a GM does mid-session without a desk
 * — move the spotlight, show the table, keep the recording going, and wind up
 * at the end. The stage first and largest, with ‹ and › for what the arrow
 * keys do on a desktop; then tonight's cards, where a tap does what a number
 * key does (IS-009); then Stop (or Start) and Sweep the shelf… (drawn as
 * "End of session…"; one name wherever the sweep is reached, IS-476).
 *
 * **Take it back** sits beside Show the table, and only while the card on
 * stage is up on the table (D271): the same call and words as the desktop's
 * "Shown to the table" list, which a phone has no room for.
 *
 * No board, no Find, no quick note, no scenes (D34, D122) — and no pointer to
 * the desktop either (D20): the phone is for when the laptop has died.
 *
 * A quiet "N waiting in Table rules & safety" line sits under the stage
 * (T15), the same words and the same nothing-when-none-wait rule as the
 * desktop aside's `WaitingCount` — a phone GM has no aside to put it in.
 */

import { Banner, Busy, Button, Icon, cx } from "../../ui/index.js";
import { SWEEP_THE_SHELF } from "../../vocabulary.js";
import { WaitingCount } from "../safety/WaitingCount.jsx";
import { CardFace } from "./CardFace.jsx";
import { displayTitle, kindOf, pronounsOf } from "./cardKinds.js";

export function GmPhone({
  name,
  cards,
  shelf,
  onRetry,
  spotlightId,
  onSpotlight,
  statLabel,
  onReveal,
  shownOf,
  takingId,
  takeBackFailed,
  onTakeBack,
  record,
  onSweep,
  onScreen,
  onTurns,
  onLines,
  linesUp = false,
  linesBusy = false,
  campaignId,
  waitingCount,
}) {
  const at = cards.findIndex((c) => c.id === spotlightId);
  const card = at >= 0 ? cards[at] : null;
  // What is up on the table for the card on stage: nothing, one showing, or a
  // card shown more than once, or a stat block shown by field (D271).
  const up = card && shownOf ? shownOf(card) : [];
  const taking = Boolean(card) && up.length > 0 && up.some((r) => r.id === takingId);
  const step = (dir) => {
    if (!cards.length) return;
    const next = ((at < 0 ? 0 : at) + dir + cards.length) % cards.length;
    onSpotlight(cards[next].id);
  };

  let body;
  if (shelf === "loading" && !cards.length) {
    body = <Busy>Loading the shelf…</Busy>;
  } else if (shelf === "failed" && !cards.length) {
    body = (
      <Banner
        kind="warn"
        title="The shelf wouldn’t load"
        actions={
          <Button size="sm" onClick={onRetry}>
            Try again
          </Button>
        }
      >
        Nothing on it has been lost.
      </Banner>
    );
  } else if (!cards.length) {
    body = (
      <p className="faint tmp__none">
        <b>Nothing on the shelf for {name}.</b>
      </p>
    );
  } else {
    body = (
      <>
        <section className="spot spot--phone" aria-label="The stage">
          <div className="spot__top">
            <span className="label">
              <Icon name="spotlight" /> Spotlight
              {card && (
                <span className="faint">
                  {" "}
                  · {at + 1} of {cards.length}
                </span>
              )}
            </span>
            <span className="grow" />
            {card && (
              <Button size="sm" variant="ghost" aria-label="Clear the stage" onClick={() => onSpotlight(null)}>
                <Icon name="close" />
              </Button>
            )}
          </div>
          {card ? (
            <>
              <h2 className="spot__title">
                {displayTitle(card)}
                {pronounsOf(card) && (
                  <>
                    {" "}
                    <span className="tc__pron">{pronounsOf(card)}</span>
                  </>
                )}
              </h2>
              <div className="spot__body tc__body">
                <CardFace card={card} statLabel={statLabel} />
              </div>
              <div className="row-wrap spot__actions">
                <Button variant="primary" onClick={() => onReveal(card)}>
                  <Icon name="reveal" /> Show to the table
                </Button>
                {up.length > 0 && (
                  <Button busy={taking} onClick={() => onTakeBack(card, up)}>
                    Take it back
                  </Button>
                )}
                {cards.length > 1 && (
                  <span className="spot__steps">
                    <Button aria-label="Previous card" onClick={() => step(-1)}>
                      ‹
                    </Button>
                    <Button aria-label="Next card" onClick={() => step(1)}>
                      ›
                    </Button>
                  </span>
                )}
              </div>
              {takeBackFailed?.cardId === card.id && (
                <Banner
                  kind="warn"
                  title={`${displayTitle(card)} is still shown to the table`}
                  actions={
                    <Button size="sm" onClick={() => onTakeBack(card, up)}>
                      Try again
                    </Button>
                  }
                >
                  Nothing else on the shelf changed.
                </Banner>
              )}
            </>
          ) : (
            <p className="faint" style={{ margin: 0 }}>
              Nothing on stage. Tap a card to put it there.
            </p>
          )}
        </section>

        {/* T15, T4(a): the same quiet count as the desktop aside, since a
            phone GM has no side panel to put it in. Nothing at all when none
            wait. */}
        <WaitingCount campaignId={campaignId} count={waitingCount} />

        <section aria-labelledby="phone-cards">
          <span className="label" id="phone-cards">
            Tonight’s cards · tap one to put it on stage
          </span>
          <ul className="plist">
            {cards.map((c, i) => {
              const on = c.id === spotlightId;
              return (
                <li key={c.id}>
                  <button
                    type="button"
                    className={cx("plist__row", on && "plist__row--on")}
                    aria-pressed={on}
                    onClick={() => onSpotlight(c.id)}
                  >
                    <span className="plist__n" aria-hidden="true">
                      {i + 1}
                    </span>
                    <span className="plist__t">{displayTitle(c)}</span>
                    <span className={c.revealed ? "tag tag--on" : "tag"}>{c.revealed ? "Shown" : kindOf(c)}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
      </>
    );
  }

  return (
    <div className="tmp tmp--gm">
      {body}
      <div className="phone-acts">
        {record}
        {onTurns && (
          <Button onClick={onTurns}>
            <Icon name="party" /> Turns
          </Button>
        )}
        {onLines && (
          <Button busy={linesBusy} onClick={onLines}>
            <Icon name="reveal" /> {linesUp ? "Take them down" : "Show lines and veils"}
          </Button>
        )}
        {onScreen && (
          <Button onClick={onScreen}>
            <Icon name="reveal" /> Show on a screen
          </Button>
        )}
        <Button onClick={onSweep}>
          <Icon name="prep" /> {SWEEP_THE_SHELF}…
        </Button>
      </div>
    </div>
  );
}
