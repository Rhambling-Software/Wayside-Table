/**
 * Chip — a small standing fact (`Chip`), and the same shape as a choice
 * (`ChipButton`). From kit.css's "Controls".
 *
 * Five kinds, each a meaning rather than a colour: `default`, `on` (the
 * current choice), `live` (happening now), `warn` (wants attention) and `gm`
 * (the GM's alone — the kit's `.chip.qbw-chip--gm` tint, dashed, so it is not
 * the colour alone that says so).
 *
 * `ChipButton` is a button, so it takes `pressed` → `aria-pressed`. Anything
 * else is spread on, which is how AudiencePicker makes a row of them into a
 * radio group: `role="radio"` with `aria-checked`. The stylesheet draws the
 * chosen chip from either attribute.
 */

import { cx } from "../cx.js";
import { Icon } from "../Icon/index.jsx";
import "./Chip.css";

const KINDS = { default: "", on: "chip--on", live: "chip--live", warn: "chip--warn", gm: "chip--gm" };

export function Chip({ kind = "default", icon, className, children, ...rest }) {
  return (
    <span className={cx("chip", KINDS[kind] ?? "", className)} {...rest}>
      {icon && <Icon name={icon} />}
      {children}
    </span>
  );
}

export function ChipButton({ kind = "default", icon, pressed, onClick, className, children, ...rest }) {
  return (
    <button
      type="button"
      className={cx("chip", "chip--btn", KINDS[kind] ?? "", className)}
      aria-pressed={pressed}
      onClick={onClick}
      {...rest}
    >
      {icon && <Icon name={icon} />}
      {children}
    </button>
  );
}
