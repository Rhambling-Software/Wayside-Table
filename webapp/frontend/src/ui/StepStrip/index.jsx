/**
 * StepStrip — the steps of a flow as pills (lane9.html's `.wiz`): done, the
 * one you are on, the ones still to do. With `onStep` the done and current
 * steps are buttons that go back to that step; a step still to do is never
 * pressable (you cannot skip ahead).
 *
 * The state is in words a name can carry: a button's `aria-label` ("Class,
 * done"), and for a plain strip visually hidden text. The ✓ is a real glyph,
 * `aria-hidden`, not `::before` content, because Chromium counts generated
 * content into a name and jsdom does not (#364).
 */

import { cx } from "../cx.js";
import "./StepStrip.css";

const WORD = { done: "done", on: "current step", todo: "to do" };

export function StepStrip({ steps, onStep, label, className, ...rest }) {
  return (
    <ol className={cx("wiz", className)} aria-label={label} {...rest}>
      {steps.map((s) => {
        const inner = (
          <>
            {s.state === "done" && (
              <span className="wiz__tick" aria-hidden="true">
                {"✓ "}
              </span>
            )}
            {s.label}
          </>
        );
        return (
          <li key={s.id} className={cx(s.state === "on" && "is-on", s.state === "done" && "is-done")}>
            {onStep && s.state !== "todo" ? (
              <button
                type="button"
                className="wiz__btn"
                aria-current={s.state === "on" ? "step" : undefined}
                aria-label={`${s.label}, ${WORD[s.state]}`}
                onClick={() => onStep(s.id)}
              >
                {inner}
              </button>
            ) : (
              <span aria-current={s.state === "on" ? "step" : undefined}>
                {inner}
                <span className="sr-only">, {WORD[s.state]}</span>
              </span>
            )}
          </li>
        );
      })}
    </ol>
  );
}
