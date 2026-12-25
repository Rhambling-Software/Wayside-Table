/**
 * PersonDisc — the initial disc used in rosters and speaker lists
 * (kit.css "Person"; the person-colour rules and the hexagon clip-path are
 * looks.css's Lapis Table block — the one look Wayside Table draws, so it is
 * baked in rather than switched).
 *
 * One colour per member (`pc`, 1-6, carried as `data-pc`); `gm` draws the
 * GM's own fixed colour instead; `off` is a seat nobody occupies any more
 * and never takes a person colour. `gm` and `off` both win over `pc`.
 *
 * Decorative by default — the usual case is a roster row that already
 * shows the name in text beside it, via `Person`. Give it `name` when the
 * disc is the only thing that says who it is.
 */

import { cx } from "../cx.js";
import "./PersonDisc.css";

export function PersonDisc({ initial, pc, gm = false, off = false, name, className, ...rest }) {
  const a11y = name ? { role: "img", "aria-label": name } : { "aria-hidden": true };
  return (
    <span
      className={cx("who__disc", gm && "who__disc--gm", off && "who__disc--off", className)}
      data-pc={!gm && !off && pc ? pc : undefined}
      {...a11y}
      {...rest}
    >
      {initial}
    </span>
  );
}

/** Person — the disc plus the name, with pronouns after it (never bold — a
 * person's pronouns are not their character's). */
export function Person({ initial, pc, gm = false, off = false, name, pronouns, className, ...rest }) {
  return (
    <span className={cx("who", className)} {...rest}>
      <PersonDisc initial={initial} pc={pc} gm={gm} off={off} />
      <span>
        {name}
        {pronouns && <span className="mem__pron"> {pronouns}</span>}
      </span>
    </span>
  );
}
