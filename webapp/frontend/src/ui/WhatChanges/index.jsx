/**
 * WhatChanges — every number that moves at a level-up, and why: a table of
 * `{ label, before, after, why }` with the two columns headed by the levels
 * they belong to (`beforeLabel` "Level 6", `afterLabel` "Level 7").
 *
 * A row with nothing before it ("Every other skill +1", what is new) says so
 * with a dash rather than an empty cell. Four columns don't fit a phone, so
 * the table keeps a width it can be read at and its region scrolls.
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
  const shown = rows.map((r) => (r.before === "" || r.before == null ? { ...r, before: NOTHING } : r));
  return (
    <Table
      className="tbl--changes"
      columns={columns}
      rows={shown}
      caption={caption}
      region={caption}
      rowKey={(r, i) => `${r.label}-${i}`}
      {...rest}
    />
  );
}
