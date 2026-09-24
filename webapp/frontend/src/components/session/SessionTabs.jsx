/**
 * The tabs of a played session (D27; the drawing's `afterTabs`; #730).
 *
 * **Read** is what everybody gets; **Review** is the GM's machinery beside it
 * rather than layered over it. A player gets no tabs at all — there would be
 * one — so the page draws this for a GM only.
 *
 * Each tab is its own address (`/sessions/:id`, `/sessions/:id/review`), so a
 * tab here is a **link** in a `nav`, marked `aria-current="page"`, not an ARIA
 * `tab`: choosing one loads another page, and the frame moves focus to its
 * heading as it does for any page (`useRouteFocus`) — which a tab panel must
 * not do. It wears lane 0's `.tabs` look all the same.
 *
 * `tabs` is a list, `[{ id, label, icon, href, count }]`, so another view is
 * one more entry: lane 7 adds **Talk** (D59).
 */

import { Icon } from "../../ui/index.js";
import "../../ui/Tabs/Tabs.css";
import "./session.css";

export default function SessionTabs({ tabs, active, routed, label = "This session" }) {
  return (
    <nav className="tabs sess-tabs" aria-label={label}>
      {tabs.map((t) => (
        <a
          key={t.id}
          className="tabs__btn"
          aria-current={t.id === active ? "page" : undefined}
          {...(routed ? routed(t.href) : { href: t.href })}
        >
          {t.icon && <Icon name={t.icon} />}
          {t.label}
          {/* A space before the count, so it is its own word to a screen
              reader ("Review 3 to do"); the flex gap draws the visual one. */}
          {t.count && (
            <>
              {" "}
              <span className="tabs__n">{t.count}</span>
            </>
          )}
        </a>
      ))}
    </nav>
  );
}
