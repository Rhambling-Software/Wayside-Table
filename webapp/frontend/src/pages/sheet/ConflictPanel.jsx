/**
 * "Changed elsewhere" (lane 11 PR 10, #737; D40): somebody else saved the sheet
 * while this window had changes on it. Nothing was sent over theirs. This
 * shows both, field by field, before the person chooses: keep theirs typed on
 * top of the other's save, or take the other's and let go of this window's.
 */

import { useEffect, useRef } from "react";
import { Button } from "../../ui/index.js";
import { draftedData } from "./live.js";
import { same } from "./editState.js";
import { valueText } from "./EditFields.jsx";

const isRow = (v) => v && typeof v === "object" && !Array.isArray(v);

/** A value as a line: rows read as their cells, nothing as a dash. */
export function conflictText(raw) {
  if (raw === null || raw === undefined || raw === "" || (Array.isArray(raw) && raw.length === 0)) return "—";
  if (Array.isArray(raw) && raw.some(isRow)) {
    return raw
      .map((r) =>
        Object.entries(r)
          .filter(([k, v]) => k !== "id" && v !== null && v !== "" && typeof v !== "object")
          .map(([, v]) => v)
          .join(" "),
      )
      .join("; ");
  }
  return valueText(raw);
}

/** The fields where what is on this window and what is on the server differ: `[{path, mine, theirs}]`. */
export function differences(server, draft, current) {
  const mine = draftedData(server.data, draft.data);
  const theirs = current.data ?? {};
  const paths = new Set([...Object.keys(draft.data), ...Object.keys(server.data ?? {}), ...Object.keys(theirs)]);
  const out = [];
  for (const path of paths) {
    // Only where somebody typed: what this window changed, or what they changed under it.
    const touched = path in draft.data || !same(server.data?.[path], theirs[path]);
    if (touched && !same(mine[path], theirs[path])) out.push({ path, mine: mine[path], theirs: theirs[path] });
  }
  return out;
}

export function ConflictPanel({ who, model, server, draft, current, onKeepMine, onTakeTheirs }) {
  const heading = useRef(null);
  useEffect(() => {
    heading.current?.focus();
  }, []);
  const rows = differences(server, draft, current);
  const name = who ?? "Someone else";
  return (
    <section className="csg cs__conflict" aria-labelledby="cs-conflict-t">
      <h2 className="csg__t" id="cs-conflict-t" ref={heading} tabIndex={-1}>
        What changed
      </h2>
      {rows.length > 0 ? (
        <table className="tbl cs__tbl" aria-label="What differs">
          <thead>
            <tr>
              <th scope="col">Field</th>
              <th scope="col">Yours</th>
              <th scope="col">{name}’s</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.path}>
                <th scope="row">{model.label(r.path)}</th>
                <td>{conflictText(r.mine)}</td>
                <td>{conflictText(r.theirs)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="rem">Nothing you typed is different from theirs.</p>
      )}
      <div className="row-wrap">
        <Button variant="primary" onClick={onKeepMine}>
          Keep mine
        </Button>
        <Button onClick={onTakeTheirs}>Use {name}’s</Button>
      </div>
    </section>
  );
}
