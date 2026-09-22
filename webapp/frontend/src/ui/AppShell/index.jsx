/**
 * AppShell — the frame everything else sits in, and the Book inside it.
 *
 *   <AppShell>
 *     <AppBar … />
 *     <LiveBar … />
 *     <Banners … />
 *     <Book rail={<Contents … />}>…the page…</Book>
 *     <Footer … />
 *     <ContentsSheet … />
 *   </AppShell>
 *
 * `AppShell` is `.app`: a column, and — the part that matters — the **query
 * container**. `container-type: inline-size; container-name: app` is on this
 * element, so every phone rule in the library is `@container app (max-width:
 * 640px)` rather than a media query or a `phone` prop. One markup draws the
 * phone and the desktop and the CSS decides which, which is why a component
 * here never asks how wide the window is and `/design` can show the phone form
 * simply by putting a state in a 390 px `.app` box.
 *
 * `Book` is the rail-and-document grid. Give it a `rail` and it becomes
 * `.book--rail`; its children are the document. The rail is a slot rather
 * than a `contents` prop so the Book never has to know what a Contents is.
 *
 * `.book__main` is a `<main>`: it is the app's one document region, and a page
 * built on the Book should not have to add a landmark the frame already owns.
 */

import { cx } from "../cx.js";
import "./AppShell.css";

export function AppShell({ className, children, ...rest }) {
  return (
    <div className={cx("app", "qb", className)} {...rest}>
      {children}
    </div>
  );
}

export function Book({ rail, className, children, ...rest }) {
  return (
    <div className={cx("book", rail && "book--rail", className)} {...rest}>
      {rail}
      <main className="book__main">{children}</main>
    </div>
  );
}
