/**
 * WhatChanges — every number that moves at a level-up, and why: a table of
 * `{ label, before, after, why }` with the two columns headed by the levels
 * they belong to (`beforeLabel` "Level 6", `afterLabel` "Level 7").
 *
 * A row with nothing before it ("Every other skill +1", what is new) says so
 * with a dash rather than an empty cell. Four columns don't fit a phone: where
 * the table's own box is narrow, the Why column goes and each reason sits
 * under what it explains instead (WhatChanges.css), so nothing is off screen.
 */

import { Table } from "../Table/index.jsx";
import "./WhatChanges.css";

const NOTHING = "—";

export function WhatChanges({ rows, beforeLabel, afterLabel, caption = "What changes", ...rest }) {
  const columns = [
    { key: "label", label: "What" },
    { key: "before", label: beforeLabel },
    { key: "after", label: afterLabel },
    { key: "why", label: "Why" },
  ];
  const shown = rows.map((r) => ({
    ...r,
    label: (
      <>
        {r.label}
        {/* One of this and the Why cell is drawn, never both. */}
        {r.why ? <small className="chg__why">{r.why}</small> : null}
      </>
    ),
    before: r.before === "" || r.before == null ? NOTHING : r.before,
  }));
  return (
    <div className="chg">
      <Table
        className="tbl--changes"
        columns={columns}
        rows={shown}
        caption={caption}
        label={caption}
        rowKey={(_, i) => `${rows[i].label}-${i}`}
        {...rest}
      />
    </div>
  );
}
