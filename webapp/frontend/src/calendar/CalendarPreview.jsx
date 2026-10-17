/**
 * The calendar editor's preview: one year's months, drawn the way the picker
 * draws them (#126). Read only; the day "today in the story" is marked.
 */

import { useId, useState } from "react";
import { groupsInYear, kindOf, columnOf, safeFormat, sameDay, stepYear, weekShape } from "./view.js";
import { MAX_YEAR } from "./engine.js";
import "./CalendarPreview.css";

function MonthTable({ definition, y, group, today }) {
  const { cols, names, wide } = weekShape(definition);
  const entry = group.entry;
  const isMonth = kindOf(entry) === "month";
  const lead = isMonth ? columnOf(definition, { y, m: group.head, d: 1 }) ?? 0 : 0;
  const cells = isMonth ? [...Array(lead).fill(null), ...Array.from({ length: entry.days }, (_, i) => i + 1)] : [];
  while (cells.length % cols) cells.push(null);
  const rows = [];
  for (let i = 0; i < cells.length; i += cols) rows.push(cells.slice(i, i + cols));
  const extras = group.entries.filter(([i]) => i !== group.head || !isMonth);
  const isToday = (m, d) => today && sameDay(today, { y, m, d });
  return (
    <table className="cpv__month">
      <caption>{entry.name}</caption>
      {isMonth && (
        <>
          <thead>
            <tr>
              {Array.from({ length: cols }, (_, c) => (
                <th key={c} scope="col" abbr={!wide && names && names[c] ? names[c] : undefined}>
                  {wide ? "" : names && names[c] ? names[c].slice(0, 2) : c + 1}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, r) => (
              <tr key={r}>
                {row.map((d, c) => (
                  <td key={c} className={isToday(group.head, d) ? "cpv__today" : undefined}>
                    {d}
                    {isToday(group.head, d) && <span className="cpv__sr"> (today in the story)</span>}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </>
      )}
      {extras.length > 0 && (
        <tfoot>
          {extras.map(([idx, e]) => (
            <tr key={idx}>
              <td colSpan={cols} className={isToday(idx, 1) ? "cpv__today cpv__named" : "cpv__named"}>
                {e.name}
                {isToday(idx, 1) && <span className="cpv__sr"> (today in the story)</span>}
              </td>
            </tr>
          ))}
        </tfoot>
      )}
    </table>
  );
}

export function CalendarPreview({ definition, today = null, initialYear = 1 }) {
  const [year, setYear] = useState(initialYear);
  const id = useId();
  const groups = groupsInYear(definition, year);
  const label = year > 0 ? `${year} ${definition.era?.label || ""}`.trim() : `${-year} ${definition.era?.before_label || ""}`.trim();
  return (
    <div className="cpv">
      <div className="cpv__bar">
        <button type="button" className="btn btn--sm" aria-label="Previous year" onClick={() => setYear((y) => stepYear(y, -1))}>
          ‹
        </button>
        <span className="cpv__year" id={`${id}y`}>
          {label}
        </span>
        <button type="button" className="btn btn--sm" aria-label="Next year" onClick={() => setYear((y) => (y >= MAX_YEAR ? y : stepYear(y, 1)))}>
          ›
        </button>
        {today && (
          <span className="faint cpv__today-text">Today in the story: {safeFormat(definition, today)}</span>
        )}
      </div>
      <div className="cpv__months" role="group" aria-labelledby={`${id}y`}>
        {groups.map((g) => (
          <MonthTable key={g.head} definition={definition} y={year} group={g} today={today} />
        ))}
      </div>
    </div>
  );
}
