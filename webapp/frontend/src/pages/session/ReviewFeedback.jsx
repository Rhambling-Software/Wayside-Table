/**
 * `## Stars and wishes` — the GM's (IS-214, #122; SESS-4).
 *
 * What the players said when Home asked them for one star and one wish. A line
 * carries a name only where its author signed it: the server leaves the rest
 * out, so this page has nothing to hide. Quiet by design — a short list, and
 * "No stars or wishes yet." when nobody has answered.
 */

import { Busy, InlineError, List } from "../../ui/index.js";

export default function ReviewFeedback({ read }) {
  if (read.status === "failed") {
    return <InlineError onRetry={read.load}>Stars and wishes did not load.</InlineError>;
  }
  if (read.status !== "done") return <Busy>Loading…</Busy>;
  const items = read.value?.items ?? [];
  if (items.length === 0) return <p className="muted">No stars or wishes yet.</p>;
  return (
    <List>
      {items.map((f, i) => (
        <li key={`${f.created_at ?? ""}-${i}`}>
          <div className="list__main">
            {f.star && (
              <div className="list__title">
                <span className="faint">Star</span> {f.star}
              </div>
            )}
            {f.wish && (
              <div className="list__title">
                <span className="faint">Wish</span> {f.wish}
              </div>
            )}
            {f.signed_by && <div className="list__sub">{f.signed_by}</div>}
          </div>
        </li>
      ))}
    </List>
  );
}
