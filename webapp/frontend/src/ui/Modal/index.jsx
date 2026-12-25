/**
 * Modal — a question the page stops for, and D12's three tiers as one API.
 *
 *   tier "ask"      a plain dialog: a title, a body, the actions you pass (or
 *                   onConfirm, which draws Cancel and the one action)
 *   tier "confirm"  a consequence stated, then Cancel and the one action
 *   tier "typed"    the same, and the action waits until the name is typed
 *
 *   confirmWhy       why the action can't be pressed yet, when it can't
 *   (tier one, undo, is not a modal: it is a quiet Banner with Undo)
 *
 * Built on <dialog>, so the browser handles the backdrop, focus containment,
 * and Escape. Focus moves to the first focusable thing inside on open and
 * returns to where it was on close (#367). The dialog is labelled by its
 * title.
 *
 * Tab also wraps inside the dialog itself, last to first and back (lane 11
 * PR 11's render check): Chromium lets Tab leave a modal <dialog> for the
 * browser's own chrome and back into the page's first control, so a keyboard
 * could land on "Skip to the page" behind the dialog. The browser's
 * containment is not relied on alone.
 */

import { useEffect, useId, useRef, useState } from "react";
import { cx } from "../cx.js";
import { Button } from "../Button/index.jsx";
import { Field } from "../Field/index.jsx";
import "./Modal.css";

const FOCUSABLE =
  "a[href], button:not([disabled]), input:not([disabled]):not([type='hidden']), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";

/** The dialog's own tab stops, in order (one per radio group: the checked one, else the first). */
function tabStops(root) {
  const seen = new Set();
  return [...root.querySelectorAll(FOCUSABLE)].filter((el) => {
    if (el.type !== "radio" || !el.name) return true;
    if (seen.has(el.name)) return false;
    const group = [...root.querySelectorAll("input[type='radio']:not([disabled])")].filter((r) => r.name === el.name);
    const stop = group.find((r) => r.checked) ?? group[0];
    if (el !== stop) return false;
    seen.add(el.name);
    return true;
  });
}

export function Modal({
  open,
  onClose,
  title,
  tier = "ask",
  consequence,
  typedName,
  confirmLabel = "Confirm",
  confirmVariant = "primary",
  confirmWhy,
  onConfirm,
  busy = false,
  actions,
  footnote,
  stickyFoot = false,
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
      const first = d.querySelector(
        "input:not([disabled]):not([type='hidden']), textarea:not([disabled]), select:not([disabled]), button:not([disabled]):not([aria-disabled='true']), [href]",
      );
      first?.focus();
      return () => {
        if (d.open) d.close();
        if (before && before.isConnected && typeof before.focus === "function") {
          before.focus();
          return;
        }
        // What opened it is gone (its row was deleted, say): land on the
        // page's heading, else <main>, rather than letting focus fall to <body>.
        const to = document.querySelector("main h1") ?? document.querySelector("main");
        if (to) {
          if (!to.hasAttribute("tabindex")) {
            to.setAttribute("tabindex", "-1");
            to.addEventListener("blur", () => to.removeAttribute("tabindex"), { once: true });
          }
          to.focus();
        }
      };
    }
    if (!open && d.open) d.close();
    return undefined;
  }, [open]);

  const onKeyDown = (e) => {
    if (e.key !== "Tab" || !ref.current) return;
    const stops = tabStops(ref.current);
    if (!stops.length) return;
    const first = stops[0];
    const last = stops[stops.length - 1];
    const at = document.activeElement;
    const inside = ref.current.contains(at);
    if (e.shiftKey && (at === first || !inside)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && (at === last || !inside)) {
      e.preventDefault();
      first.focus();
    }
  };

  const onCancel = (e) => {
    e.preventDefault();
    onClose?.();
  };
  // The typed name is forgotten when the dialog closes, whichever way it did.
  const onClosed = () => setTyped("");
  const ready = tier !== "typed" || typed.trim() === (typedName ?? "").trim();

  let acts = actions;
  // An action with no buttons of its own always gets them, whatever the tier:
  // two dialogs once asked for something and gave no way to say yes (#1725).
  if (tier === "confirm" || tier === "typed" || (onConfirm && !actions)) {
    acts = (
      <>
        <Button onClick={onClose}>Cancel</Button>
        <Button
          variant={confirmVariant}
          onClick={onConfirm}
          busy={busy}
          why={confirmWhy ?? (!ready ? `Type “${typedName}” to continue.` : undefined)}
        >
          {confirmLabel}
        </Button>
      </>
    );
  }

  return (
    <dialog
      ref={ref}
      className={cx("modal", stickyFoot && "modal--foot", className)}
      aria-labelledby={titleId}
      aria-modal="true"
      onCancel={onCancel}
      onClose={onClosed}
      onKeyDown={onKeyDown}
    >
      <h3 id={titleId}>{title}</h3>
      {consequence && <p className="modal__danger">{consequence}</p>}
      {children}
      {tier === "typed" && (
        <Field
          id={typedId}
          label={
            <>
              Type <b>{typedName}</b> to confirm
            </>
          }
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          autoComplete="off"
        />
      )}
      {acts && (
        <div className="modal__acts">
          {footnote && <p className="modal__note">{footnote}</p>}
          {acts}
        </div>
      )}
    </dialog>
  );
}
