/**
 * Picker — search a list, filter it by kind, choose one; the chosen entry's
 * card sits beside the list (under it on a phone: `.picker` is one column
 * under the shell's phone query), and `footer` is the room under the card for
 * the Add button.
 *
 * `results`: `[{ id, name, kind, note?, muted? }]` (`muted` greys the row; it can still be read). `selected` is an id. The list is a
 * list of buttons, the chosen one `aria-pressed`. `renderCard(result)` draws
 * the card; nothing chosen draws none. `kinds` (`[{ value, label }]`, with
 * `kind` and `onKind`) is optional. The result count is announced politely.
 */

import { Field, Select } from "../Field/index.jsx";
import { cx } from "../cx.js";
import "./Picker.css";

export function Picker({
  query,
  onQuery,
  kinds,
  kind,
  onKind,
  results,
  selected,
  onSelect,
  renderCard,
  footer,
  label = "Search",
  // True while the first answer is still coming: "Searching…", not a
  // "Nothing matches." that flashes before the list arrives (#1243).
  pending = false,
  className,
  ...rest
}) {
  const chosen = results.find((r) => r.id === selected);
  const n = results.length;
  return (
    <div className={cx("picker", className)} {...rest}>
      <div className="picker__q">
        <Field label={label} type="search" value={query} onChange={(e) => onQuery?.(e.target.value)} />
        {kinds && <Select label="Kind" value={kind} onChange={(e) => onKind?.(e.target.value)} options={kinds} />}
      </div>
      <div className="picker__body">
      <div className="picker__find">
        <p className="sr-only" role="status">
          {n === 0 ? (pending ? "Searching" : "Nothing matches") : `${n} ${n === 1 ? "result" : "results"}`}
        </p>
        {n === 0 ? (
          <p className="picker__none faint">{pending ? "Searching…" : "Nothing matches."}</p>
        ) : (
          <ul className="list">
            {results.map((r) => (
              <li key={r.id} className={[r.id === selected && "is-on", r.muted && "is-muted"].filter(Boolean).join(" ") || undefined}>
                <button type="button" className="picker__row" aria-pressed={r.id === selected} onClick={() => onSelect?.(r.id)}>
                  <span>{r.name}</span>
                  <span className="k">{r.note ? `${r.kind} · ${r.note}` : r.kind}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="picker__side">
        {chosen && renderCard ? (
          <div className="picker__card">{renderCard(chosen)}</div>
        ) : renderCard ? (
          <p className="picker__empty faint">Choose one to see it here.</p>
        ) : null}
        {footer ? <div className="picker__foot">{footer}</div> : null}
      </div>
      </div>
    </div>
  );
}
