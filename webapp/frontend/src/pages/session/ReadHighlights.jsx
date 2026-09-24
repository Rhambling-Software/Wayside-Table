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

import { Banner, Busy, Button, Chip } from "../../ui/index.js";
import { clockOf } from "./read.js";

export default function ReadHighlights({ read }) {
  if (read.status === "failed") {
    return (
      <Banner
        kind="warn"
        title="The highlights would not load"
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

  return (
    <div className="sess-hl">
      {(read.result ?? []).map((h) => {
        const draft = h.approved === false;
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
                        Draft — publishes when the summary is approved
                      </Chip>
                    )}
                  </span>
                )}
              </p>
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
                      Draft — publishes when the summary is approved
                    </Chip>
                  )}
                </cite>
              )}
            </blockquote>
          </div>
        );
      })}
    </div>
  );
}
