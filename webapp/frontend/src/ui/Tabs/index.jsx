/**
 * Tabs — one list of sections, one of them showing (shell.css's `.tabs`, the
 * campaign page's Upcoming / Completed / Cancelled).
 *
 * A `role="tablist"` of `role="tab"` buttons, each `aria-selected` and each
 * pointing at its panel with `aria-controls`. One tab stop, as the pattern
 * asks: the arrows move along the row and wrap, Home and End go to the ends,
 * and moving selects — the panels here are cheap, so there is nothing to be
 * gained by asking for Enter as well.
 *
 * A count is `.tabs__n` inside the tab's own name, so a screen reader reads
 * "Upcoming 3" rather than leaving the number to the eye.
 *
 * `TabPanel` is the other half. Give both the same `idPrefix` and the tab's
 * id, and the two are wired to each other; left to itself Tabs makes its own
 * prefix, which keeps the ids unique but leaves `aria-controls` pointing at
 * something nobody rendered.
 */

import { useId } from "react";
import { cx } from "../cx.js";
import "./Tabs.css";

const STEP = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 };

export const tabId = (prefix, id) => `${prefix}tab-${id}`;
export const panelId = (prefix, id) => `${prefix}panel-${id}`;

export function Tabs({ tabs = [], active, onChange, label = "Sections", idPrefix, className, ...rest }) {
  const auto = useId();
  const pre = idPrefix ?? auto;
  const onKeyDown = (e) => {
    const btns = Array.from(e.currentTarget.closest('[role="tablist"]').querySelectorAll('[role="tab"]'));
    const here = btns.indexOf(e.currentTarget);
    let next = null;
    if (e.key in STEP) next = (here + STEP[e.key] + btns.length) % btns.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = btns.length - 1;
    if (next === null) return;
    e.preventDefault();
    onChange?.(tabs[next].id);
    btns[next].focus();
  };
  // One tab stop, whatever `active` says: with none of them on, the first (#1761).
  const stop = tabs.some((t) => t.id === active) ? active : tabs[0]?.id;
  return (
    <div className={cx("tabs", className)} role="tablist" aria-label={label} {...rest}>
      {tabs.map((t) => {
        const on = t.id === active;
        return (
          <button
            key={t.id}
            type="button"
            role="tab"
            id={tabId(pre, t.id)}
            className="tabs__btn"
            aria-selected={on}
            aria-controls={panelId(pre, t.id)}
            tabIndex={t.id === stop ? 0 : -1}
            onClick={() => onChange?.(t.id)}
            onKeyDown={onKeyDown}
          >
            {t.label}
            {t.count != null && <span className="tabs__n">{t.count}</span>}
          </button>
        );
      })}
    </div>
  );
}

export function TabPanel({ idPrefix, id, active, className, children }) {
  if (!active) return null;
  return (
    <div
      className={className}
      role="tabpanel"
      id={panelId(idPrefix, id)}
      aria-labelledby={tabId(idPrefix, id)}
      tabIndex={0}
    >
      {children}
    </div>
  );
}
