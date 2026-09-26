/**
 * Columns — a page and a side column beside it on a big screen (D110).
 *
 * Under the side-column breakpoint (`tokens.css`, the one place it is
 * written) the two stack, the side column first; at it and over it, the side
 * column moves to the right of the page and stays in view as the page
 * scrolls. Nothing here names a width or a breakpoint: the layout reads the
 * switches the tokens set, so a page gains a side column by using this and
 * never by writing a media query of its own.
 *
 *   <Columns side={<OnThisPage of={ref} />} sideWhen="beside">…</Columns>
 *
 * `sideWhen`:
 *   "always"  the side column is part of the page at every width — Storyline's
 *             chapters, a strip over the story until there is room beside it
 *   "beside"  it exists only beside the page — "On this page", which says
 *             nothing on a phone that scrolling does not
 *
 * **The side column is first in the markup.** It is a way round the page, so
 * someone tabbing or reading in order meets it before the page rather than
 * after all of it — the order a phone draws it in, too. On a big screen the
 * grid puts it on the right without changing that order.
 *
 * With no `side` it is only the page, so a page whose side column depends on
 * data (a story with chapters in it) does not hold an empty column open.
 *
 * The side column's width is `--side`; a page whose side column carries a
 * card rather than a list of links widens it on its own class.
 */

import { cx } from "../cx.js";
import "./Columns.css";

export function Columns({ side, sideWhen = "always", className, children, ...rest }) {
  const hasSide = Boolean(side);
  return (
    <div className={cx("cols", !hasSide && "cols--solo", className)} {...rest}>
      {hasSide && (
        <div className={cx("cols__side", sideWhen === "beside" && "cols__side--beside")}>{side}</div>
      )}
      <div className="cols__main">{children}</div>
    </div>
  );
}
