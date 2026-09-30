/**
 * Dice — a creation or levelling roll, drawn: each die, a dropped die struck
 * through, the total once, and the expression ("4d6, drop lowest"). It only
 * displays; nothing here rolls (D85: dice appear at creation and levelling,
 * never as a roll button).
 *
 * The strike is a picture, so a dropped die also says "dropped" in text (read
 * by assistive technology, not drawn).
 */

import { cx } from "../cx.js";
import "./Dice.css";

export function Dice({ dice, total, expression, className, ...rest }) {
  return (
    <span className={cx("dice", className)} {...rest}>
      <span className="dice__row">
        {dice.map((d, i) => (
          <i key={i} className={d.dropped ? "is-drop" : undefined} title={`d${d.sides}`}>
            {d.value}
            {d.dropped && <span className="sr-only"> dropped</span>}
          </i>
        ))}
      </span>
      {total != null && <b className="dice__total">{total}</b>}
      {expression && <span className="dice__expr">{expression}</span>}
    </span>
  );
}
