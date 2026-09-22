/**
 * Form — the column a form's rows sit in, and the row of actions at its foot
 * (shell.css "Forms"). `Field`, `Select` and `Textarea` are the rows.
 *
 * A real `<form>` with a real submit, because that is what makes Enter in a
 * text field save the thing — `onSubmit` is called with the event already
 * prevented, since every form in this app posts through `useAsync` and none
 * of them navigates.
 *
 * `FormTwo` is the two-up row for fields that belong side by side (From /
 * Until), and collapses to one column when there is no room for two.
 * `FormActions` is the foot: the submit, then Cancel, then whatever says how
 * it went (a `SaveState`, a `Busy`).
 */

import { cx } from "../cx.js";
import "./Form.css";

export function Form({ onSubmit, className, children, ...rest }) {
  return (
    <form
      className={cx("form", className)}
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit?.(e);
      }}
      {...rest}
    >
      {children}
    </form>
  );
}

export function FormTwo({ className, children, ...rest }) {
  return (
    <div className={cx("form__two", className)} {...rest}>
      {children}
    </div>
  );
}

export function FormActions({ className, children, ...rest }) {
  return (
    <div className={cx("form__acts", className)} {...rest}>
      {children}
    </div>
  );
}
