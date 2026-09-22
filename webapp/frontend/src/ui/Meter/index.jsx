/**
 * Meter — a bar showing progress toward a cap: AI credits, storage, a
 * plan's usage (kit.css "D49: plan & billing").
 */

import { cx } from "../cx.js";
import "./Meter.css";

export function Meter({ value, max = 100, label, className, ...rest }) {
  const pct = max > 0 ? Math.min(100, Math.max(0, (value / max) * 100)) : 0;
  return (
    <div
      className={cx("meter", className)}
      role="meter"
      aria-valuenow={value}
      aria-valuemin={0}
      aria-valuemax={max}
      aria-label={label}
      {...rest}
    >
      <span style={{ width: `${pct}%` }} />
    </div>
  );
}
