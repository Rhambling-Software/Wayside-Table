/**
 * InlineError — the one line beside a control that failed.
 *
 * Not a banner and not a modal: a banner is for something the page wants you
 * to know, this is for the one thing you just tried. `role="alert"`, so it is
 * read when it appears rather than waiting to be found, and the warning icon
 * beside the words so the state is never the colour alone (#367).
 *
 * `onRetry` puts the next action in the sentence, as a `.linkish` button —
 * "Try again", or whatever `retryLabel` says. The sentence itself should say
 * what failed; "Something went wrong" is not one of these.
 *
 * An add-on's refusal can bring a link of its own (`ui/refusalAction.js`).
 */

import { cx } from "../cx.js";
import { refusalAction } from "../refusalAction.js";
import { Icon } from "../Icon/index.jsx";
import "./InlineError.css";

export function InlineError({ children, onRetry, retryLabel = "Try again", className, ...rest }) {
  const action = refusalAction(children);
  return (
    <p className={cx("form__err", className)} role="alert" {...rest}>
      <Icon name="warning" />
      <span>{children}</span>
      {action && <a href={action.href}>{action.label}</a>}
      {onRetry && (
        <button type="button" className="linkish" onClick={onRetry}>
          {retryLabel}
        </button>
      )}
    </p>
  );
}
