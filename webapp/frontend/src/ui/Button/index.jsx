/**
 * Button — four weights, and two things the kit had no rule for.
 *
 * - `busy`: the button is doing what it says. It shows the spinner beside its
 *   label, says so to assistive technology (`aria-busy`), and will not fire
 *   again until the work is done. The label stays, so the person knows what is
 *   in flight.
 * - `why`: a disabled control says why (the brief §8; #367). The button is
 *   `aria-disabled` rather than `disabled`, so it keeps its place in the tab
 *   order and a screen reader reads the reason, which is also visible beside
 *   it. A plain `disabled` with no reason is still allowed for the cases where
 *   the reason is on the page already.
 *
 * Renders an `<a class="btn">` when given `href`, so a link that looks like a
 * button is still a link.
 */

import { useId } from "react";
import { cx } from "../cx.js";
import "./Button.css";

const VARIANTS = { primary: "btn--primary", ghost: "btn--ghost", danger: "btn--danger", default: "" };

export function Button({
  variant = "default",
  size,
  block = false,
  busy = false,
  why,
  disabled = false,
  type = "button",
  href,
  onClick,
  className,
  children,
  ...rest
}) {
  const whyId = useId();
  const off = disabled || busy || Boolean(why);
  const cls = cx(
    "btn",
    VARIANTS[variant] ?? "",
    size === "sm" && "btn--sm",
    size === "lg" && "btn--lg",
    block && "btn--block",
    busy && "btn--busy",
    className,
  );
  const inner = (
    <>
      {busy && <span className="spin" aria-hidden="true" />}
      {children}
    </>
  );
  const guard = (e) => {
    if (off) {
      e.preventDefault();
      return;
    }
    onClick?.(e);
  };
  const shared = {
    className: cls,
    onClick: guard,
    "aria-busy": busy || undefined,
    "aria-disabled": why || busy ? true : undefined,
    "aria-describedby": why ? whyId : undefined,
    ...rest,
  };
  const el = href ? (
    <a href={off ? undefined : href} role={off ? "link" : undefined} {...shared}>
      {inner}
    </a>
  ) : (
    <button type={type} disabled={disabled && !why && !busy} {...shared}>
      {inner}
    </button>
  );
  if (!why) return el;
  return (
    <span className="btnw">
      {el}
      <span className="btn__why" id={whyId}>
        {why}
      </span>
    </span>
  );
}
