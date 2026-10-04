/**
 * List — the `.list` roster/row list (shell.css "Lists") and its row.
 *
 * `ListRow` holds `title` and optional `sub` in `.list__main`, optional
 * `leading` content (a disc, an icon) before it, and optional `end` content
 * (a chip, a status) in `.list__end`. When `onClick` is given the row's
 * title becomes a button — never the `<li>` itself, so the row's other
 * controls (an `end` button, a leading link) stay independently reachable.
 */

import { cx } from "../cx.js";
import "./List.css";

export function List({ className, children, ...rest }) {
  return (
    <ul className={cx("list", className)} {...rest}>
      {children}
    </ul>
  );
}

export function ListRow({ leading, title, sub, end, onClick, className, ...rest }) {
  return (
    <li className={className} {...rest}>
      {leading}
      <div className="list__main">
        <div className="list__title">
          {onClick ? (
            <button type="button" className="linkish linkish--block" onClick={onClick}>
              {title}
            </button>
          ) : (
            title
          )}
        </div>
        {sub && <div className="list__sub">{sub}</div>}
      </div>
      {end && <span className="list__end">{end}</span>}
    </li>
  );
}
