/**
 * useOnClickOutside — call `onOutside` when a pointer goes down anywhere
 * outside `ref`. What closes a popover when you click past it (Menu).
 *
 *   useOnClickOutside(anchorRef, onClose, open);
 *   useOnClickOutside(anchorRef, onClose, open, { on: "click" });
 *
 * Four decisions worth knowing:
 *
 * - It listens for the press, not the click. A click is only delivered when
 *   press and release land on the same element, so a drag that starts in a
 *   panel and ends outside it — selecting text, then letting go — would leave
 *   the panel open, and a press inside that scrolls a list away under the
 *   pointer would close it.
 * - Except with `on: "click"`, for a panel whose closing moves what is under
 *   the pointer (the audience picker in a dialog, #918). Closed on the press,
 *   the dialog re-lays out before the release, the release lands somewhere
 *   else, and the control the reader aimed at never gets its click. Closed on
 *   the click, the click has already found its target, so it both closes the
 *   panel and does what the reader meant.
 * - It listens in the capture phase, so a handler between the press and the
 *   document cannot keep the popover open by stopping propagation.
 * - `active` is a parameter rather than the caller's `if`, because a hook
 *   cannot be called conditionally. Nothing is subscribed while it is false.
 */

import { useEffect } from "react";

export function useOnClickOutside(ref, onOutside, active = true, { on = "press" } = {}) {
  useEffect(() => {
    if (!active || !onOutside) return undefined;
    const outside = (e) => {
      const el = ref.current;
      if (el && !el.contains(e.target)) onOutside(e);
    };
    const events = on === "click" ? ["click"] : ["mousedown", "touchstart"];
    for (const name of events) document.addEventListener(name, outside, true);
    return () => {
      for (const name of events) document.removeEventListener(name, outside, true);
    };
  }, [ref, onOutside, active, on]);
}
