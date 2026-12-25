/**
 * Highlights, as everybody reads them (SE-104, SE-105, SE-111, SE-113; the
 * drawing's `highlightsList`; #116's endpoint; #730).
 *
 * A quote says who said it ("— Nix Tallow"); a moment is just what happened,
 * with where it falls on the recording's clock ("at 2:41"). The server decides
 * who reads what: a player gets the approved ones only, a GM every one — so a
 * GM's draft wears the drawing's chip, "Draft — publishes when the summary is
 * approved", and nobody mistakes it for something the table can already see.
 * Adding, editing and deleting them is the Review tab's.
 *
 * Loading says so; a failure says the rest of the page is fine and offers to
 * try again. When a player has nothing approved to read, the page leaves the
 * section out altogether (SE-113) — that is `read.js`'s `readSections`.
 */

import { Banner, Busy, Button, Chip, ChipButton, InlineError } from "../../ui/index.js";
import { voteLineOfTheNight, withdrawLineOfTheNightVote } from "../../api/highlights.js";
import { clockOf } from "./read.js";
import { BestMark, bestFirst, closesText, shortOf, useLineOfTheNight } from "./lineOfTheNight.jsx";

export default function ReadHighlights({ read, sessionId }) {
  const { lotn, busy, failed, act } = useLineOfTheNight(sessionId);
  if (read.status === "failed") {
    return (
      <Banner
        kind="warn"
        title="Wayside Table couldn’t load the highlights"
        actions={
          <Button size="sm" onClick={read.retry}>
            Try again
          </Button>
        }
      >
        The rest of the page is fine.
      </Banner>
    );
  }
  if (read.status !== "done") return <Busy>Loading highlights…</Busy>;

  const items = read.result ?? [];
  const bestId = lotn ? lotn.best_highlight_id : (items.find((h) => h.is_best)?.id ?? null);
  const voting = Boolean(lotn?.can_vote);
  const closed = lotn?.state === "closed";
  const mine = lotn?.my_vote_highlight_id ?? null;

  const vote = (h) =>
    act(() => (mine === h.id ? withdrawLineOfTheNightVote(sessionId) : voteLineOfTheNight(sessionId, h.id)));

  // While voting is open the server names no winner, so a vote control and the
  // mark never meet on one line; after it closes there is no control at all.
  const voteChip = (h) => {
    if (!voting || h.approved === false) return null;
    const on = mine === h.id;
    return (
      <ChipButton
        className="hl__vote"
        pressed={on}
        disabled={busy}
        aria-label={`${on ? "Your vote" : "Vote for this line"}: “${shortOf(h.text)}”`}
        onClick={() => vote(h)}
      >
        {on ? "Your vote" : "Vote for this line"}
      </ChipButton>
    );
  };

  return (
    <div className="sess-hl">
      {voting && (
        <p className="muted sess-hl__voting">
          Vote for the line of the night · closes {closesText(lotn.closes_at)}
        </p>
      )}
      {failed && <InlineError>Wayside Table couldn’t save your vote. Try again.</InlineError>}
      {bestFirst(items, bestId).map((h) => {
        const draft = h.approved === false;
        const mark = h.id === bestId ? <BestMark votes={closed ? lotn.vote_counts?.[h.id] : undefined} /> : null;
        const chip = voteChip(h);
        const ctl =
          mark || chip ? (
            <span className="hl__acts">
              {mark}
              {chip}
            </span>
          ) : null;
        if (h.kind === "moment") {
          const at = clockOf(h.timestamp_ref);
          return (
            <div className="hl" key={h.id}>
              <p className="moment">
                {h.text}
                {(at || draft) && (
                  <span className="moment__t">
                    {at && `at ${at}`}
                    {draft && (
                      <Chip kind="warn" className="hl__draft">
                        Draft until a GM approves the summary
                      </Chip>
                    )}
                  </span>
                )}
              </p>
              {ctl}
            </div>
          );
        }
        return (
          <div className="hl" key={h.id}>
            <blockquote className="quote">
              “{h.text}”
              {(h.speaker || draft) && (
                <cite>
                  {h.speaker && `— ${h.speaker}`}
                  {draft && (
                    <Chip kind="warn" className="hl__draft">
                      Draft until a GM approves the summary
                    </Chip>
                  )}
                </cite>
              )}
            </blockquote>
            {ctl}
          </div>
        );
      })}
    </div>
  );
}
