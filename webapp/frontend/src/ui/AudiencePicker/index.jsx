/**
 * AudiencePicker — the one control for who can see something (#593).
 *
 * Five audiences, the prototype's own words and icons (shared/talk.js's
 * `audPill`):
 *
 *   table   Everyone at the table        every member, GM and player
 *   party   The party                    whoever plays one of the characters
 *   mine    Just you and the GM          the writer and the GM, nobody else
 *   chosen  Chosen people                named people, plus the GM
 *   gm      GMs only
 *
 * The GM is inside every audience. That is the model, not a policy a page may
 * relax, which is why "and the GM" is in the words rather than in a footnote.
 *
 * Anything narrower than the table reads in the GM tint (shell.css's "Who can
 * see something"), so a private thread is never mistaken for a public one at a
 * glance — and it keeps that tint when it is the choice, since what it says
 * does not change with being chosen.
 *
 * Drawn as a row of `ChipButton`s in a `role="radiogroup"`: one tab stop, the
 * arrows moving the choice. This is the compact form, for a switch between a
 * few audiences that name nobody (a session's notes). The drawn control — a
 * pill that opens a dialog with a sentence under each choice and, for "Chosen
 * people", the list of who — is `AudienceControl` beside it (lane 7, #733),
 * which is what anything that names people uses.
 */

import { cx } from "../cx.js";
import { ChipButton } from "../Chip/index.jsx";
import "./AudiencePicker.css";

const STEP = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 };

/** The five, in the order a picker offers them: widest first. */
export const AUDIENCES = ["table", "party", "mine", "chosen", "gm"];

const ICONS = { table: "members", party: "party", mine: "lock", chosen: "people", gm: "gm" };
/* Narrower than the table: the GM tint. */
const NARROW = new Set(["mine", "chosen", "gm"]);

export function audienceLabel(kind, viewerName) {
  if (kind === "table") return "Everyone at the table";
  if (kind === "party") return "The party";
  if (kind === "gm") return "GMs only";
  if (kind === "chosen") return "Chosen people";
  return viewerName ? `Just ${viewerName} and the GM` : "Just you and the GM";
}

export function AudiencePicker({
  value,
  onChange,
  viewerName,
  options = AUDIENCES,
  label = "Who can see this",
  className,
  ...rest
}) {
  const onKeyDown = (e) => {
    const btns = Array.from(e.currentTarget.closest('[role="radiogroup"]').querySelectorAll('[role="radio"]'));
    const here = btns.indexOf(e.currentTarget);
    let next = null;
    if (e.key in STEP) next = (here + STEP[e.key] + btns.length) % btns.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = btns.length - 1;
    if (next === null) return;
    e.preventDefault();
    onChange?.(options[next]);
    btns[next].focus();
  };
  // With none of them chosen, the first is the way in from the keyboard (#1761).
  const stop = options.includes(value) ? value : options[0];
  return (
    <div className={cx("audpick", className)} role="radiogroup" aria-label={label} {...rest}>
      {options.map((k) => {
        const on = k === value;
        return (
          <ChipButton
            key={k}
            role="radio"
            aria-checked={on}
            tabIndex={k === stop ? 0 : -1}
            kind={NARROW.has(k) ? "gm" : "default"}
            icon={ICONS[k]}
            onClick={() => onChange?.(k)}
            onKeyDown={onKeyDown}
          >
            {audienceLabel(k, viewerName)}
          </ChipButton>
        );
      })}
    </div>
  );
}
