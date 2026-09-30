/**
 * Derivation — a computed value shown once, large, with the terms it is made
 * of small beneath ("10 + Dex 4 + Prof 8 + Item 1"). Never a repeated
 * "= total": the total is the big number and nothing else says it again.
 *
 * On a phone the terms sit behind a real button ("How it's worked out",
 * IS-404/405). Phone and desktop are one markup (ui/README.md): the button is
 * always rendered, and Derivation.css shows it, and hides the terms until it
 * is pressed, only under the shell's phone query. `collapsible={false}` keeps
 * the terms in view everywhere.
 *
 * `terms` and `modifiers` are `[{ label, value, note? }]`, drawn in order.
 * `override` (a string, "Set by the GM") says the total was typed over.
 */

import { useId, useState } from "react";
import { cx } from "../cx.js";
import "./Derivation.css";

const sign = (v) => (typeof v === "number" && v < 0 ? `−${Math.abs(v)}` : String(v));

function Term({ t }) {
  // A constant whose label is its own figure ("10", and the value 10) is said once.
  const label = String(t.label ?? "").trim();
  const value = sign(t.value);
  const text = label && label !== value && label !== String(t.value) ? `${label} ${value}` : value;
  return (
    <>
      {text}
      {t.note ? <span className="der__note"> ({t.note})</span> : null}
    </>
  );
}

export function Derivation({ total, terms = [], modifiers = [], override, collapsible = true, bare = false, className, ...rest }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const all = [...terms, ...modifiers];
  return (
    <div className={cx("der", collapsible && "der--fold", className)} {...rest}>
      {/* `bare`: the terms of a figure another control already shows large
          (Hit points' "51 / 68"), so the total is not said a second time. */}
      {!bare && <b className="der__total">{sign(total)}</b>}
      {collapsible && all.length > 0 && (
        <button type="button" className="der__btn" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
          How it&rsquo;s worked out
        </button>
      )}
      {all.length > 0 && (
        <span className="der__terms" id={id} data-open={open ? "true" : undefined}>
          {all.map((t, i) => (
            <span key={i}>
              {i > 0 ? " + " : ""}
              <Term t={t} />
            </span>
          ))}
        </span>
      )}
      {override ? <span className="der__override">{override}</span> : null}
    </div>
  );
}
