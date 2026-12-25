/**
 * Shown to the table (TB-053 to TB-056; the drawing's `shownStrip`).
 *
 * What is up on the players' screens right now, each with **Take it back**.
 * Not there at all when nothing is shown. It is also the only place a reveal
 * whose card has gone can still be taken down, because a reveal outlives its
 * card — so a row says so when its card is no longer on the shelf. The
 * players' page picks the change up on its own poll; nothing here talks to it.
 */

import { Banner, Button, Icon } from "../../ui/index.js";

const TARGET_WORDS = { players: "Players", discord: "Discord", screen: "The shared screen" };

export function targetsLine(targets) {
  return (targets ?? []).map((t) => TARGET_WORDS[t] ?? t).join(" · ");
}

export function ShownStrip({ reveals, cardIds, cardTitles, takingId, failed, onTakeBack, onRetry }) {
  if (failed) {
    return (
      <section className="shown" aria-label="Shown to the table">
        <span className="label">
          <Icon name="reveal" /> Shown to the table
        </span>
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load what’s shown"
          actions={
            <Button size="sm" onClick={onRetry}>
              Try again
            </Button>
          }
        >
          The players still see it; only this list is missing.
        </Banner>
      </section>
    );
  }
  if (!reveals.length) return null;
  return (
    <section className="shown" aria-labelledby="shown-head">
      <span className="label" id="shown-head">
        <Icon name="reveal" /> Shown to the table
      </span>
      <ul className="shown__list">
        {reveals.map((r) => {
          const gone = r.shelf_card_id && !cardIds.has(r.shelf_card_id);
          return (
            <li key={r.id}>
              <span id={`shown-${r.id}`}>{(r.shelf_card_id && cardTitles?.get(r.shelf_card_id)) || r.title}</span>
              <span className="faint">
                {targetsLine(r.targets)}
                {gone && " · its card is off the shelf"}
              </span>
              <span className="shown__act">
                {takingId === r.id ? (
                  <span className="faint" role="status">
                    <span className="spin" aria-hidden="true" /> Taking it back…
                  </span>
                ) : (
                  <button
                    type="button"
                    className="linkish linkish--block"
                    aria-describedby={`shown-${r.id}`}
                    onClick={() => onTakeBack(r)}
                  >
                    Take it back
                  </button>
                )}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
