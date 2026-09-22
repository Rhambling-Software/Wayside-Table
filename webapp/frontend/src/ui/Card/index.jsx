/**
 * Card — the `.card` surface (kit.css "Surfaces"), and `Panel`, its plainer
 * sibling with no padding of its own (a frame other layout fills).
 *
 * `lift` adds a shadow (`.card--lift`) for a card that should read as raised
 * above the page. `as` renders a different element (an `<article>`, a
 * `<li>`) while keeping the class, for a card that is itself a list item or
 * a piece of semantic content.
 */

import { cx } from "../cx.js";
import "./Card.css";

export function Card({ as: As = "div", lift = false, className, children, ...rest }) {
  return (
    <As className={cx("card", lift && "card--lift", className)} {...rest}>
      {children}
    </As>
  );
}

export function Panel({ as: As = "div", className, children, ...rest }) {
  return (
    <As className={cx("panel", className)} {...rest}>
      {children}
    </As>
  );
}
