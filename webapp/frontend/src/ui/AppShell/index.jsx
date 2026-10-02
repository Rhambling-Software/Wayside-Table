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

/**
 * `mainId` makes the `<main>` a place focus can be sent: it gets the id a
 * `SkipLink` names and `tabIndex={-1}`, which lets it take focus without
 * joining the tab order. Only the app's own frame passes one — `/design` draws
 * a dozen Books, and a dozen elements with one id is no target at all.
 * `mainRef` is the element, for whoever moves focus to it.
 *
 * The scroller is `.book__scroll`, not the `<main>` (#1020): it holds the
 * `<main>` and then `foot`, as siblings, so the footer scrolls with the page
 * and is a top-level `contentinfo` rather than one nested in the page's
 * landmark. `scrollRef` is the scroller, for whoever restores its position.
 */
export function Book({ rail, className, children, mainId, mainRef, scrollRef, foot, ...rest }) {
  return (
    <div className={cx("book", rail && "book--rail", className)} {...rest}>
      {rail}
      <div className="book__scroll" ref={scrollRef}>
        <main
          className="book__main"
          id={mainId}
          ref={mainRef}
          tabIndex={mainId ? -1 : undefined}
        >
          {children}
        </main>
        {foot}
      </div>
    </div>
  );
}

/**
 * Skip to the page (SH-7, `IS-292`, WCAG 2.4.1 Bypass Blocks).
 *
 * The first thing a keyboard reaches on every page, so the app bar and the
 * Contents are one Tab and Enter away from being skipped rather than a dozen
 * stops to walk through on every screen. Out of sight until it has focus, then
 * drawn over the top-left of the app bar, as the kit draws it.
 *
 * A real `href="#…"`, so it is a link to every assistive technology and still
 * works with no script — but pressing it moves focus itself rather than
 * leaving that to the fragment, because a fragment change is an address change
 * the router and the leave guard would both have to reason about, for a jump
 * that goes nowhere. `target` is the id of the element to land on, which must
 * be able to take focus (`Book`'s `mainId` makes it so).
 *
 * `shown` draws it in its focused state without focus, for `/design`.
 */
export function SkipLink({ target, shown = false, className, children = "Skip to the page", ...rest }) {
  const onClick = (e) => {
    const el = document.getElementById(target);
    if (!el) return;
    e.preventDefault();
    el.focus();
  };
  return (
    <a className={cx("skip", shown && "skip--shown", className)} href={`#${target}`} onClick={onClick} {...rest}>
      {children}
    </a>
  );
}
