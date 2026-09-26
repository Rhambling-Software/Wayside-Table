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
 *   carries `.tablemode`, the midnight palette in either theme, on purpose.
 */

import { useRef } from "react";
import { useLocation } from "react-router";
import { AppShell, SkipLink } from "../../ui/index.js";
import { useDocumentTitle } from "../../hooks/useDocumentTitle.js";
import { useRouteFocus } from "../../shell/useRouteFocus.js";
import "./TableMode.css";

export const TABLE_MAIN = "table-main";

/**
 * `legacy`: the page inside is one not yet rebuilt (the players' face until
 * PR 6), written against its own type rules, so the main is not `.qb`.
 */
export function TableFrame({ bar, title, legacy = false, children }) {
  const { pathname, hash, key } = useLocation();
  const frameRef = useRef(null);
  useDocumentTitle(title);
  // The whole frame, so the bar's heading is what an arrival lands on.
  useRouteFocus(frameRef, pathname, hash, { arrived: key !== "default" });

  return (
    <AppShell className="tm tablemode" ref={frameRef} tabIndex={-1}>
      <SkipLink className="qb" target={TABLE_MAIN} />
      {bar}
      <main className={legacy ? "tm__body tm__body--legacy" : "tm__body qb"} id={TABLE_MAIN} tabIndex={-1}>
        {children}
      </main>
    </AppShell>
  );
}
