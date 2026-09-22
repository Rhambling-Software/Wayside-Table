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
 *
 * **No `qb` here** (lane 1). The base type rules are scoped to `.qb`
 * (`base.css`) so the pages not yet rebuilt keep their own look until their
 * lane replaces them — and every one of them renders inside this shell now, as
 * the Book's children. So `.qb` cannot be on the element they sit in: the
 * frame puts it on each chrome piece instead (`src/shell/AppFrame.jsx`), and
 * `/design` puts it on its own root. It goes back on this element on the day
 * the last old page goes.
 */

import { cx } from "../cx.js";
import "./AppShell.css";

export function AppShell({ className, children, ...rest }) {
  return (
    <div className={cx("app", className)} {...rest}>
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
