/**
 * Table mode's frame (lane 5, #731; the drawing's `tableFrame`).
 *
 * Table mode **replaces the Book** rather than sitting in it: no Contents, no
 * footer (D15), no live bar (IS-309 — the live bar points here). So it is a
 * layout of its own, outside `AppFrame`, still behind sign-in, the way the
 * setup wizard is. What the frame promised every page it keeps here too:
 *
 * - **Skip to the page** is the first Tab (SH-7, IS-292), past the bar.
 * - **Focus on arrival** (#780): coming here from another page puts focus on
 *   the bar's heading, which names the session, so a screen reader says where
 *   you are; loading the address fresh leaves the browser's own start alone.
 * - It is the `.app` container, so the kit's phone rules apply (D34), and it
 *   says which face it is (`data-face`, from `usePhone`, which also counts a
 *   phone held sideways, D272) for the table's own phone rules. It
 *   carries `.tablemode`, the midnight palette in either theme, on purpose.
 */

import { useRef } from "react";
import { useLocation } from "react-router";
import { AppShell, SkipLink, cx } from "../../ui/index.js";
import { useDocumentTitle } from "../../hooks/useDocumentTitle.js";
import { useRouteFocus } from "../../shell/useRouteFocus.js";
import { usePhone } from "./usePhone.js";
import "./TableMode.css";

export const TABLE_MAIN = "table-main";

/** `bodyClass`: a face's own layout on the main (the players' single column). */
export function TableFrame({ bar, title, bodyClass, children }) {
  const { pathname, hash, key } = useLocation();
  const frameRef = useRef(null);
  const phone = usePhone();
  useDocumentTitle(title);
  // The whole frame, so the bar's heading is what an arrival lands on.
  useRouteFocus(frameRef, pathname, hash, { arrived: key !== "default" });

  return (
    <AppShell className="tm tablemode" ref={frameRef} tabIndex={-1} data-face={phone ? "phone" : undefined}>
      <SkipLink className="qb" target={TABLE_MAIN} />
      {bar}
      <main className={cx("tm__body qb", bodyClass)} id={TABLE_MAIN} tabIndex={-1}>
        {children}
      </main>
    </AppShell>
  );
}
