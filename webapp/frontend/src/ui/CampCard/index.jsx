/**
 * CampCard — a campaign, as Home draws it (`Card`'s campaign kind, build plan
 * §3.2; shell.css "Home and you").
 *
 * Name, what it is, what is happening this week and what happened last time,
 * the recap's first line, and the one or two things to do about it. It is a
 * still, not a data component: the page decides the words, because "in 4 days,
 * 22 hours" ticks, "being played now" is a state of the session and "you run
 * it" is a fact about the reader — none of which belongs in the library.
 *
 *   name     the campaign's name
 *   chips    what it is, beside the name ("New", "One-shot", "Archived")
 *   meta     one line: the game, the members, what you are to it
 *   week     [[term, value], …] — the `This week` / `Last time` pairs
 *   last     the recap's first sentence
 *   actions  the buttons
 *   dim      an archived campaign, drawn quieter (and labelled, always)
 *
 * `CampGrid` is the grid they sit in: two columns where there is room, one on
 * a phone, decided by the shell's container query and never by a prop.
 */

import { Fragment } from "react";
import { cx } from "../cx.js";
import { Card } from "../Card/index.jsx";
import "./CampCard.css";

export function CampGrid({ className, children, ...rest }) {
  return (
    <div className={cx("campgrid", className)} {...rest}>
      {children}
    </div>
  );
}

export function CampCard({ name, chips, meta, week, last, actions, dim = false, className, ...rest }) {
  return (
    <Card as="article" className={cx("camp", dim && "camp--dim", className)} {...rest}>
      <h3 className="camp__name">
        {name}
        {chips}
      </h3>
      {meta && <div className="camp__meta">{meta}</div>}
      {week?.length > 0 && (
        <dl className="camp__week">
          {week.map(([term, value]) => (
            <Fragment key={term}>
              <dt>{term}</dt>
              <dd>{value}</dd>
            </Fragment>
          ))}
        </dl>
      )}
      {last && <p className="camp__last">{last}</p>}
      {actions && <div className="row-wrap">{actions}</div>}
    </Card>
  );
}
