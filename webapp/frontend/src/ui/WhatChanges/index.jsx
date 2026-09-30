/**
 * WhatChanges — every number that moves at a level-up, and why: a table of
 * `{ label, before, after, why }` with the two columns headed by the levels
 * they belong to (`beforeLabel` "Level 6", `afterLabel` "Level 7").
 */

import { Table } from "../Table/index.jsx";

export function WhatChanges({ rows, beforeLabel, afterLabel, caption = "What changes", ...rest }) {
  const columns = [
    { key: "label", label: "What" },
    { key: "before", label: beforeLabel },
    { key: "after", label: afterLabel },
    { key: "why", label: "Why" },
  ];
  return <Table columns={columns} rows={rows} caption={caption} rowKey={(r, i) => `${r.label}-${i}`} {...rest} />;
}
