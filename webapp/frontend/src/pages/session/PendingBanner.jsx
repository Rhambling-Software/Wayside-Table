/**
 * The corrections waiting to be applied (D31, D104, IS-317; the drawing's GM
 * banner; #730, lane 4).
 *
 * Corrections to the events are a batch — the summary is rewritten once, not
 * after every change — but they are saved as they are made, and shared by the
 * campaign's GMs, so neither a closed tab nor another device loses them. The
 * banner sits at the top of Review while there are any:
 *
 * - "Three changes waiting to be applied / Saved as you made them — they will
 *   still be here if you close this. Nothing changes in the summary until you
 *   rewrite it." — or, for a set found on arrival, "Made this morning." (the
 *   server knows when, not on which device), and by whom if it was another
 *   GM. **Rewrite the summary** and **Discard the three**.
 * - A set made against a summary that has been written again since can only
 *   be discarded, and says why.
 * - Once they are applied: "Three changes applied", and where the version
 *   before went.
 *
 * Nothing waiting is no banner at all. The corrections themselves are made
 * in the events, below.
 */

import { Banner, Button } from "../../ui/index.js";
import { countWordCap } from "../../components/session/words.js";
import { pendingWords } from "./review.js";

export default function PendingBanner({ pending, fresh, me, now, applied, onRewrite, onDiscard }) {
  if (applied) {
    return (
      <Banner
        kind="quiet"
        className="sess-pending"
        title={`${countWordCap(applied)} ${applied === 1 ? "change" : "changes"} applied`}
      >
        The summary was rewritten from {applied === 1 ? "it" : "them"} just now. The version before
        is in Versions.
      </Banner>
    );
  }
  const set = pending?.value;
  const count = set?.corrections?.length ?? 0;
  if (!count) return null;
  // Whoever changed the set last, when it was not you.
  const last = [...set.corrections].sort((a, b) =>
    String(b.updated_at).localeCompare(String(a.updated_at)),
  )[0];
  const by = last?.created_by && last.created_by.id !== me ? last.created_by.name.split(" ")[0] : null;
  const words = pendingWords({
    count,
    updatedAt: set.updated_at,
    by,
    fresh,
    stale: set.stale,
    now,
  });
  return (
    <Banner
      kind={set.stale ? "warn" : "gm"}
      className="sess-pending"
      title={words.title}
      actions={
        <>
          {!set.stale && (
            <Button size="sm" variant="primary" onClick={onRewrite}>
              Rewrite the summary
            </Button>
          )}
          <Button size="sm" onClick={onDiscard}>
            {words.discard}
          </Button>
        </>
      }
    >
      {words.body}
    </Banner>
  );
}
