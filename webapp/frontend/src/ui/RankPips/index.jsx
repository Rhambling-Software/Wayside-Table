/**
 * RankPips — a proficiency rank on a named scale as pips and the rank word.
 * PF2e: untrained, trained, expert, master, legendary. 5e: none, proficient,
 * expertise. `scale` is the ordered names, `value` the index into it. The
 * first name is the empty rank, so it has no pip of its own: a scale of N
 * names draws N - 1 pips.
 *
 * The rank is text (the word beside the pips), so assistive technology reads
 * it as text; the pips are decoration and `aria-hidden`.
 */

import { cx } from "../cx.js";
import "./RankPips.css";

export function RankPips({ value = 0, scale, className, ...rest }) {
  const i = Math.min(Math.max(0, value), scale.length - 1);
  return (
    <span className={cx("rank", className)} {...rest}>
      <span className="rank__pips" aria-hidden="true">
        {scale.slice(1).map((name, n) => (
          <i key={name} className={n < i ? "on" : undefined} />
        ))}
      </span>
      <span className="rank__word">{scale[i]}</span>
    </span>
  );
}
