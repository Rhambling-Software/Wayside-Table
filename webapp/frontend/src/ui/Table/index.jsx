/**
 * Table — a plain data table (shell.css ".tbl"), wrapped in `.scroll-x` so
 * a wide table never widens the page around it.
 *
 * `columns`: `[{ key, label, align }]`. `rows`: plain objects read by
 * `key`. `rowKey` picks a stable row key when a row's own `id` field isn't
 * called `id`; defaults to the row's index. `stack` turns each row into a
 * card on a phone (under 640px): every cell on its own line, headed by its
 * column's label (`data-label`); a column with `bare: true` or a non-text
 * label shows its cell with no heading. `roll` is the roll-table look:
 * the first column narrow and in the mono face, for a die result.
 */

import { cx } from "../cx.js";
import "./Table.css";

export function Table({ columns, rows, caption, className, rowKey, roll = false, stack = false, label, ...rest }) {
  // `label`: a table wider than a phone scrolls sideways, so its box is a
  // region a keyboard can reach and scroll (axe: scrollable-region-focusable).
  const region = label ? { tabIndex: 0, role: "region", "aria-label": label } : {};
  return (
    <div className="scroll-x" {...region}>
      <table className={cx("tbl", roll && "tbl--roll", stack && "tbl--stack", className)} {...rest}>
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
                <td
                  key={col.key}
                  style={col.align ? { textAlign: col.align } : undefined}
                  data-label={stack && !col.bare && typeof col.label === "string" ? col.label : undefined}
                >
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
