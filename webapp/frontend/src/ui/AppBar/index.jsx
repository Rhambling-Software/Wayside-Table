/**
 * AppBar — the bar along the top (SH-1). One bar, everywhere.
 *
 *   <AppBar
 *     crumb={[{ label: "The Amberwake Accord", href: "/c/1" }, { label: "This week" }]}
 *     title="This week"
 *     sub="The Amberwake Accord"
 *     search={<Search … />}
 *     bell={<Bell … />}
 *     me={<AccountMenu … />}
 *     onContents={() => setSheet(true)}
 *   />
 *
 * **There is no `phone` prop.** The kit builds two bars — `appbar2(o)` branches
 * on `o.phone` — because a mockup page knows which frame it is drawing. An app
 * does not: the same bar has to become the phone bar when the window narrows,
 * without a re-render and without measuring anything. So this renders one
 * markup and `@container app (max-width: 640px)` decides, which is why the
 * phone-only pieces (the page title and its sub-line, the Contents button) and
 * the desktop-only ones (the breadcrumb, the identity disc) are all here, each
 * shown by the query rather than by JavaScript.
 *
 * What the query does, in the kit's words:
 *   - the wordmark shrinks to its mark: "Wayside Table" → "WT", by hiding the
 *     tails of the two words rather than swapping the text
 *   - the breadcrumb goes and `title`/`sub` take its place
 *   - the identity disc goes (the Contents sheet carries the account menu on a
 *     phone instead — SH-4, 15 September) and the Contents button arrives
 *   - a bar carrying a search box drops the wordmark and the title with it
 *     (SH-1, 15 September: the page's own heading already says where you are)
 *
 * `search`, `bell` and `me` are slots, rendered bare so each component's own
 * root is the bar's flex child. `me` is the one that has to be hidden on a
 * phone, and the kit's `.appbar__me` is the disc's own button rather than a
 * place in the bar, so the slot gets its own wrapper, `.appbar__you`.
 */

import { Fragment } from "react";
import { cx } from "../cx.js";
import { Button } from "../Button/index.jsx";
import { Icon } from "../Icon/index.jsx";
import "./AppBar.css";

export function AppBar({
  brand = "Wayside Table",
  brandHref,
  crumb,
  title,
  sub,
  search,
  bell,
  me,
  onContents,
  contentsOpen = false,
  className,
  ...rest
}) {
  const [first = "", second = ""] = String(brand).split(" ");
  const trail = crumb?.length ? crumb.length - 1 : 0;
  return (
    <header className={cx("appbar", className)} {...rest}>
      {/* "Wayside Table", and "WT" when the tails are hidden. The first letter of
          each word is outside `.appbar__word`, so the mark is what is left. */}
      {/* With a `brandHref` it is the way back Home (#1020), named for where it
          goes since two letters of a logo do not say. Without one (`/design`,
          the kit's bars) it is the plain mark it always was. */}
      {(() => {
        const mark = (
          <>
            {first.slice(0, 1)}
            <span className="appbar__word">{`${first.slice(1)} `}</span>
            <span>
              {second.slice(0, 1)}
              <span className="appbar__word">{second.slice(1)}</span>
            </span>
          </>
        );
        return brandHref ? (
          // Named by its own text, not an aria-label: on a phone the words'
          // tails are hidden and "WT" is what shows, and a label of "Wayside
          // Table, home" would not contain it (WCAG 2.5.3, #1302).
          <a className="appbar__brand" href={brandHref}>
            {mark}
            <span className="sr-only">, home</span>
          </a>
        ) : (
          <span className="appbar__brand">{mark}</span>
        );
      })()}

      {/* The kit's reading (lane1.html's CRUMB): the campaign in the ink
          colour, the page after it in the soft one — you are in the campaign,
          and the page is where in it. The last item is still the page
          (`aria-current`), whichever is bold. */}
      {crumb?.length > 0 && (
        <nav className="crumb" aria-label="Breadcrumb">
          {crumb.map((c, i) => {
            const here = i === trail;
            const label = i === 0 ? <b>{c.label}</b> : c.label;
            return (
              <Fragment key={`${c.label}-${i}`}>
                {i > 0 && <span aria-hidden="true">›</span>}
                {c.href && !here ? (
                  <a href={c.href} title={c.label}>{label}</a>
                ) : (
                  <span aria-current={here ? "page" : undefined} title={c.label}>
                    {label}
                  </span>
                )}
              </Fragment>
            );
          })}
        </nav>
      )}

      {/* The phone's answer to the breadcrumb. Always rendered: it is also what
          pushes the bell and Contents to the end when there is no title. */}
      <div className="appbar__here">
        {title && <div className="appbar__title">{title}</div>}
        {sub && <div className="appbar__sub">{sub}</div>}
      </div>

      <span className="grow appbar__gap" />
      {search}
      {bell}
      {me && <span className="appbar__you">{me}</span>}
      {onContents && (
        <Button
          size="sm"
          className="appbar__contents"
          onClick={onContents}
          aria-label="Contents"
          aria-haspopup="dialog"
          aria-expanded={contentsOpen}
        >
          <Icon name="contents" />
        </Button>
      )}
    </header>
  );
}
