/**
 * Fold — a section folded away at the foot of a page: archived and deleted
 * items (shell.css "HOME-4: archived and binned campaigns, folded at the
 * foot of Home"). Opens with the kit's `more` icon beside the summary text.
 */

import { cx } from "../cx.js";
import { Icon } from "../Icon/index.jsx";
import "./Fold.css";

export function Fold({ summary, open = false, children, className, ...rest }) {
  return (
    <details className={cx("fold", className)} open={open} {...rest}>
      <summary>
        <Icon name="more" />
        {summary}
      </summary>
      {children}
    </details>
  );
}
