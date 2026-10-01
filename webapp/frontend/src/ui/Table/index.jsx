/**
 * Table — a plain data table (shell.css ".tbl"), wrapped in `.scroll-x` so
 * a wide table never widens the page around it.
 *
 * `columns`: `[{ key, label, align }]`. `rows`: plain objects read by
 * `key`. `rowKey` picks a stable row key when a row's own `id` field isn't
 * called `id`; defaults to the row's index. `roll` is the roll-table look:
 * the first column narrow and in the mono face, for a die result.
 *
 * `region` names the scrolling wrapper for a table that is wider than a
 * phone: the wrapper becomes a labelled region a keyboard can focus and
 * scroll (WCAG 2.1.1), the way the sheet's wide lists do.
 */

import { cx } from "../cx.js";
import "./Table.css";

export function Table({ columns, rows, caption, className, rowKey, roll = false, region, ...rest }) {
  const scroll = region ? { role: "region", "aria-label": region, tabIndex: 0 } : {};
  return (
    <div className="scroll-x" {...scroll}>
      <table className={cx("tbl", roll && "tbl--roll", className)} {...rest}>
        {caption && <caption>{caption}</caption>}
        <thead>
          <tr>
            {columns.map((col) => (
              <th key={col.key} style={col.align ? { textAlign: col.align } : undefined}>
                {col.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={rowKey ? rowKey(row, i) : i}>
              {columns.map((col) => (
                <td key={col.key} style={col.align ? { textAlign: col.align } : undefined}>
                  {row[col.key]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
