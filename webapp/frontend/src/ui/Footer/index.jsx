/**
 * Footer — the one line at the bottom of the app (SH-1, round two).
 *
 *   <Footer version="4.5.0" links={[{ label: "Help", href: "/help" }, …]} />
 *
 * The case for having one is not that pages ought to have footers. Two
 * surfaces in the catalogue have no door anywhere else in the app — the
 * accessibility statement (D4, from #367) and the rules licences and notices
 * (#553) — and neither belongs in the Contents, which is for the campaign you
 * are reading. The version is there for a different reason: people run this
 * themselves, and "what are you running?" is the first question any bug report
 * needs answered, so it is tabular and it is first.
 *
 * Not drawn in Table mode. That screen is furniture at a table and nobody
 * sitting at one wants a licence link; the rule is in the stylesheet, so a
 * page does not have to remember.
 */

import { cx } from "../cx.js";
import "./Footer.css";

export function Footer({ version, links = [], className, ...rest }) {
  return (
    <footer className={cx("foot", className)} {...rest}>
      {version && <span className="foot__v">Wayside Table {version}</span>}
      {/* For people who knew it by its old name (#1799). Goes with the release
          after 5.5. */}
      {version && (
        <span className="foot__item">
          <span className="foot__sep" aria-hidden="true">
            ·
          </span>
          <span>Formerly Quest Board</span>
        </span>
      )}
      {/* Each separator travels with the link that follows it, in one
          no-wrap unit, so a wrapped row can start a line with a dot but never
          end one with it (#1023). */}
      {links.map((l, i) =>
        i > 0 || version ? (
          <span className="foot__item" key={l.label}>
            <span className="foot__sep" aria-hidden="true">
              ·
            </span>
            <a href={l.href} rel={l.rel}>
              {l.label}
            </a>
          </span>
        ) : (
          <a key={l.label} href={l.href} rel={l.rel}>
            {l.label}
          </a>
        ),
      )}
    </footer>
  );
}
