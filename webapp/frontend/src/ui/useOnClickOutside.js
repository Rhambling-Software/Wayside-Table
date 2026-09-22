/**
 * useOnClickOutside — call `onOutside` when a pointer goes down anywhere
 * outside `ref`. What closes a popover when you click past it (Menu).
 *
 *   useOnClickOutside(anchorRef, onClose, open);
 *
 * Three decisions worth knowing:
 *
 * - It listens for the press, not the click. A click is only delivered when
 *   press and release land on the same element, so a drag that starts in a
 *   panel and ends outside it — selecting text, then letting go — would leave
 *   the panel open, and a press inside that scrolls a list away under the
 *   pointer would close it.
 * - It listens in the capture phase, so a handler between the press and the
 *   document cannot keep the popover open by stopping propagation.
 * - `active` is a parameter rather than the caller's `if`, because a hook
 *   cannot be called conditionally. Nothing is subscribed while it is false.
 */

import { useEffect } from "react";

export function useOnClickOutside(ref, onOutside, active = true) {
  useEffect(() => {
    if (!active || !onOutside) return undefined;
    const down = (e) => {
      const el = ref.current;
      if (el && !el.contains(e.target)) onOutside(e);
    };
    document.addEventListener("mousedown", down, true);
    document.addEventListener("touchstart", down, true);
    return () => {
      document.removeEventListener("mousedown", down, true);
      document.removeEventListener("touchstart", down, true);
    };
  }, [ref, onOutside, active]);
}
