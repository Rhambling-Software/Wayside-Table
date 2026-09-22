/**
 * Icon — the sixty-seven duotone icons of the redesign (#661), as one component.
 *
 * The geometry is `paths.js`, generated from the prototype's icons.js so the
 * app draws exactly what the icon catalogue on the review site draws. Every
 * icon is two layers: `s`, the filled secondary shape, drawn first, and `p`,
 * the stroked primary lines on top. Icon.css renders both from the tokens
 * `--i-stroke`, `--i-cap`, `--i-join` and `--i-s-fill`, so the look is the
 * stylesheet's business and the component never names a colour.
 *
 * Decorative by default (`aria-hidden`); give it a `label` when the icon is
 * the only thing that says what a control does.
 */

import { createElement } from "react";
import { cx } from "../cx.js";
import { ICONS, NAMES } from "./paths.js";
import "./Icon.css";

export const ICON_NAMES = NAMES;

function layer(list, cls) {
  return list.map(([tag, attrs], i) => createElement(tag, { key: `${cls}${i}`, className: cls, ...attrs }));
}

export function Icon({ name, label, size, className }) {
  const def = ICONS[name];
  if (!def) {
    if (import.meta.env.DEV) console.warn(`Icon: no icon named "${name}"`);
    return null;
  }
  const a11y = label ? { role: "img", "aria-label": label } : { "aria-hidden": true };
  return (
    <svg
      className={cx("qi", size === "lg" && "qi--lg", className)}
      viewBox="0 0 24 24"
      focusable="false"
      data-icon={name}
      {...a11y}
    >
      {layer(def.s, "qi-s")}
      {layer(def.p, "qi-p")}
    </svg>
  );
}
