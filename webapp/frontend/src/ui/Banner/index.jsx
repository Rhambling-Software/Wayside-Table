/**
 * Banner — one thing the page wants you to know, with what to do about it.
 *
 * Four kinds, each its own colour and words, never the colour alone:
 *   quiet  a fact, or a success that stays (a save landed; something removed, with Undo)
 *   warn   something needs doing, or did not work
 *   live   a session is being played, or recording
 *   gm     the GM's alone
 *
 * D12's first tier lives here: a reversible action is a quiet banner with an
 * Undo, not a question beforehand. A warn or live banner is an alert to
 * assistive technology; the others are status.
 */

import { cx } from "../cx.js";
import { refusalAction } from "../refusalAction.js";
import { Icon } from "../Icon/index.jsx";
import "./Banner.css";

const ICONS = { quiet: "good", warn: "warning", live: "live", gm: "gm-only" };

export function Banner({ kind = "quiet", icon, title, children, actions, className, ...rest }) {
  const name = icon === false ? null : (icon ?? ICONS[kind]);
  const action = refusalAction([title, children]);
  const role = kind === "warn" || kind === "live" ? "alert" : "status";
  return (
    <div className={cx("banner", `banner--${kind}`, className)} role={role} {...rest}>
      {name && <Icon name={name} />}
      <span className="banner__body">
        {title && <span className="banner__t">{title}</span>}
        {children && <span className="banner__d">{children}</span>}
        {action && <a href={action.href}>{action.label}</a>}
      </span>
      {actions && <span className="banner__acts">{actions}</span>}
    </div>
  );
}
