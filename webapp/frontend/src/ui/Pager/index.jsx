/**
 * Pager — numbered pages under a long list (#1240).
 *
 * A `<nav aria-label="Pages">` of buttons: Previous, the page numbers with
 * ellipses where the range is long, Next. The current page carries
 * `aria-current="page"`. It changes no URL itself; `onPage(n)` is the page's
 * to act on, so the page decides whether that is a history entry. A page
 * number's name is "Page 3", which contains the visible "3".
 *
 * Nothing renders for one page.
 */

import { cx } from "../cx.js";
import "./Pager.css";

/** The numbers to show: all of them up to seven, else the ends and a window. */
export function pageItems(page, pages) {
  if (pages <= 7) return Array.from({ length: pages }, (_, i) => i + 1);
  const keep = new Set([1, 2, pages - 1, pages, page - 1, page, page + 1]);
  const nums = [...keep].filter((n) => n >= 1 && n <= pages).sort((a, b) => a - b);
  const out = [];
  nums.forEach((n, i) => {
    // A gap of one page is the page itself: an ellipsis for one number is silly.
    if (i > 0 && n - nums[i - 1] > 1) out.push(n - nums[i - 1] === 2 ? n - 1 : "gap");
    out.push(n);
  });
  return out;
}

export function Pager({ page, pages, onPage, label = "Pages", className }) {
  if (!(pages > 1)) return null;
  const items = pageItems(page, pages);
  return (
    <nav className={cx("pager", className)} aria-label={label}>
      <ul className="pager__list">
        <li>
          <button type="button" className="btn btn--sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>
            Previous
          </button>
        </li>
        {items.map((n, i) =>
          n === "gap" ? (
            <li key={`gap${i}`} className="pager__gap" aria-hidden="true">
              …
            </li>
          ) : (
            <li key={n}>
              <button
                type="button"
                className={cx("btn btn--sm pager__n", n === page && "pager__n--now")}
                aria-label={`Page ${n}`}
                aria-current={n === page ? "page" : undefined}
                onClick={() => onPage(n)}
              >
                {n}
              </button>
            </li>
          ),
        )}
        <li>
          <button type="button" className="btn btn--sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>
            Next
          </button>
        </li>
      </ul>
    </nav>
  );
}
