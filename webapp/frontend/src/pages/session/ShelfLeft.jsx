/**
 * A played session's way back to its table, for the GM (IS-476, #1020; the
 * drawing's line under `Still to do`).
 *
 * Two links, on Read and on Review alike:
 *
 * - **Sweep the shelf**, while any card from the session is still on its
 *   shelf, with how many: it opens Table mode with the sweep up
 *   (`?sweep=1`, D111).
 * - **Open the table**, always: the evening's board as it was left — the
 *   cards, the scenes, what was shown. Table mode does not close when a
 *   session ends; nothing on a played session's page said so.
 *
 * The drawing has the first of them at the foot of Review's checklist only
 * (D28). A GM arrives on Read, and the owner's review could not find either
 * from there, so both are on both tabs. A player has neither: what the table
 * was shown is Read's own "Shown at the table".
 */

import { Button, cx } from "../../ui/index.js";
import { countWordCap } from "../../components/session/words.js";
import { SWEEP_THE_SHELF } from "../../vocabulary.js";

export default function ShelfLeft({ session, shelf, routed, className }) {
  const left = shelf?.length ?? 0;
  return (
    <p className={cx("sess__meta sess-shelf", className)}>
      {left > 0 && (
        <span>
          {countWordCap(left)} {left === 1 ? "card" : "cards"} from this session{" "}
          {left === 1 ? "is" : "are"} still on the shelf.
        </span>
      )}
      {/* One group, so the two wrap under the sentence together, and start
          where the sentence does (SessionPage.css). */}
      <span className="sess-shelf__links">
        {left > 0 && (
          <Button size="sm" variant="ghost" {...routed(`/sessions/${session.id}/table?sweep=1`)}>
            {SWEEP_THE_SHELF} <span aria-hidden="true">→</span>
          </Button>
        )}
        <Button size="sm" variant="ghost" {...routed(`/sessions/${session.id}/table`)}>
          Open the table <span aria-hidden="true">→</span>
        </Button>
      </span>
    </p>
  );
}
