/**
 * Doc — the document frame every page in the book is built from
 * (shell.css "Book: rail + document"): `Doc` is the page itself, `Section`
 * a rule-off block inside it, `KV` a definition list of facts, and
 * `StatRow` a row of big numbers ("14 sessions · 11 played …").
 */

import { Fragment } from "react";
import { cx } from "../cx.js";
import "./Doc.css";

/**
 * `before` is the one slot above the label: a bar that belongs to the document
 * rather than to the page it sits in. A settings section's "‹ Settings" is the
 * case it exists for (`IS-310`) — it has to be inside the document's padding,
 * and it has to be above the eyebrow, which is why it is a prop and not a
 * child.
 *
 * `full` is the combined wide-screen treatment (D110): the document takes the
 * whole width the rail leaves, and its prose the long measure, rather than the
 * centred 96rem frame every other page has. This week is the page it is for.
 */
export function Doc({ before, label, title, lead, meta, full = false, children, className, ...rest }) {
  return (
    <div className={cx("doc", full && "doc--full", className)} {...rest}>
      {before}
      {label && <span className="label">{label}</span>}
      {title && <h1>{title}</h1>}
      {lead && <p className="doc__lead">{lead}</p>}
      {meta && <div className="doc__meta">{meta}</div>}
      {children}
    </div>
  );
}

export function Section({ title, first = false, head, id, children, className, ...rest }) {
  return (
    <section className={cx("sec", first && "sec--first", className)} id={id} {...rest}>
      {head ? (
        <div className="sec__head">
          {title && <h2>{title}</h2>}
          {head}
        </div>
      ) : (
        title && <h2>{title}</h2>
      )}
      {children}
    </section>
  );
}

export function KV({ rows, className, ...rest }) {
  return (
    <dl className={cx("kv", className)} {...rest}>
      {rows.map(([term, value], i) => (
        <Fragment key={`${term}-${i}`}>
          <dt>{term}</dt>
          <dd>{value}</dd>
        </Fragment>
      ))}
    </dl>
  );
}

export function StatRow({ stats, className, ...rest }) {
  return (
    <div className={cx("stat-row", className)} {...rest}>
      {stats.map(({ value, label }, i) => (
        <div key={`${label}-${i}`}>
          <b>{value}</b>
          <span>{label}</span>
        </div>
      ))}
    </div>
  );
}
