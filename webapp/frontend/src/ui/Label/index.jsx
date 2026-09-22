/**
 * Label — the eyebrow (`.label`, base.css "Base"), used over a section and
 * for field names. Sentence case: the kit's tracked capitals are retired
 * (`prototype/shared/looks.css:153`), and base.css says why.
 *
 * The class is already styled globally (every page that loads `src/ui`
 * loads base.css once); this component only picks the element — a `<span>`
 * by default, or whatever `as` gives.
 */

import { cx } from "../cx.js";

export function Label({ as: As = "span", className, children, ...rest }) {
  return (
    <As className={cx("label", className)} {...rest}>
      {children}
    </As>
  );
}
