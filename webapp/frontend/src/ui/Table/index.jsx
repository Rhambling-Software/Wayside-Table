/**
 * Table — a plain data table (shell.css ".tbl"), wrapped in `.scroll-x` so
 * a wide table never widens the page around it.
 *
 * `columns`: `[{ key, label, align }]`. `rows`: plain objects read by
 * `key`. `rowKey` picks a stable row key when a row's own `id` field isn't
 * called `id`; defaults to the row's index. `roll` is the roll-table look:
 * the first column narrow and in the mono face, for a die result.
 */

import { cx } from "../cx.js";
import "./Table.css";

export function Table({ columns, rows, caption, className, rowKey, roll = false, label, ...rest }) {
  // `label`: a table wider than a phone scrolls sideways, so its box is a
  // region a keyboard can reach and scroll (axe: scrollable-region-focusable).
  const region = label ? { tabIndex: 0, role: "region", "aria-label": label } : {};
  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className="scroll-x" {...region}>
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
