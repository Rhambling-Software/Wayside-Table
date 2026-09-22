/**
 * Modal — a question the page stops for, and D12's three tiers as one API.
 *
 *   tier "ask"      a plain dialog: a title, a body, the actions you pass
 *   tier "confirm"  a consequence stated, then Cancel and the one action
 *   tier "typed"    the same, and the action waits until the name is typed
 *   (tier one, undo, is not a modal: it is a quiet Banner with Undo)
 *
 * Built on <dialog>, so the browser handles the backdrop, focus containment,
 * and Escape. Focus moves to the first focusable thing inside on open and
 * returns to where it was on close (#367). The dialog is labelled by its
 * title.
 */

import { useEffect, useId, useRef, useState } from "react";
import { cx } from "../cx.js";
import { Button } from "../Button/index.jsx";
import "./Modal.css";

export function Modal({
  open,
  onClose,
  title,
  tier = "ask",
  consequence,
  typedName,
  confirmLabel = "Confirm",
  confirmVariant = "primary",
  onConfirm,
  busy = false,
  actions,
  children,
  className,
}) {
  const ref = useRef(null);
  const titleId = useId();
  const typedId = useId();
  const [typed, setTyped] = useState("");

  useEffect(() => {
    const d = ref.current;
    if (!d) return undefined;
    if (open && !d.open) {
      const before = document.activeElement;
      d.showModal();
      const first = d.querySelector("input, textarea, select, button:not([aria-disabled='true']), [href]");
      first?.focus();
      return () => {
        if (d.open) d.close();
        if (before && typeof before.focus === "function") before.focus();
      };
    }
    if (!open && d.open) d.close();
    return undefined;
  }, [open]);

  const onCancel = (e) => {
    e.preventDefault();
    onClose?.();
  };
  // The typed name is forgotten when the dialog closes, whichever way it did.
  const onClosed = () => setTyped("");
  const ready = tier !== "typed" || typed.trim() === (typedName ?? "").trim();

  let acts = actions;
  if (tier === "confirm" || tier === "typed") {
    acts = (
      <>
        <Button onClick={onClose}>Cancel</Button>
        <Button
          variant={confirmVariant}
          onClick={onConfirm}
          busy={busy}
          why={!ready ? `Type “${typedName}” to continue.` : undefined}
        >
          {confirmLabel}
        </Button>
      </>
    );
  }

  return (
    <dialog ref={ref} className={cx("modal", className)} aria-labelledby={titleId} onCancel={onCancel} onClose={onClosed}>
      <h3 id={titleId}>{title}</h3>
      {consequence && <p className="modal__danger">{consequence}</p>}
      {children}
      {tier === "typed" && (
        <div className="form__row">
          <label className="form__lab" htmlFor={typedId}>
            Type <b>{typedName}</b> to confirm
          </label>
          <input
            className="field"
            id={typedId}
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            autoComplete="off"
          />
        </div>
      )}
      {acts && <div className="modal__acts">{acts}</div>}
    </dialog>
  );
}
