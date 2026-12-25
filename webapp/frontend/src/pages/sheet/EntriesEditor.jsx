/**
 * The rows a sheet took from the loaded content, being edited (lane 11 PR 11,
 * #737; IS-409 to IS-411): each row's own fields — how many, where it is,
 * invested or equipped, prepared, its rank — Remove, and "Add from the loaded
 * content". A row whose pack is gone keeps its name and last numbers, and says
 * where it came from ("Tidal Press pack, removed 14 Sep").
 *
 * The row's own fields are drafted and saved with the rest of the sheet
 * (`editState`'s `entry`), on the version the edits sit on. A column a rest
 * resets (a spell's `expended`) is the table's, not an input here.
 */

import { useId } from "react";
import { Button, Icon, cx } from "../../ui/index.js";
import { ADD_FROM_THE_LOADED_CONTENT } from "../../vocabulary.js";
import { rowPlace } from "../../utils/focusSoon.js";
import { LockButton, LockedChip, ValueControl } from "./EditFields.jsx";
import { GoneChip, goneText } from "./Fields.jsx";
import { hotColumns } from "./hot.js";
import { capitalise, rowName } from "./model.js";
import { problemsFor } from "./editState.js";

const INPUTS = new Set(["int", "number", "enum", "bool", "quantity", "modifier"]);

/** The columns of a row a person edits: the kind's row fields, less the table's own. */
export function rowInputs(definition, field, kind) {
  const hot = hotColumns(definition)[field] ?? new Set();
  const row = { ...(definition?.entries?.[kind]?.row ?? {}), ...(definition?.fields?.[field]?.row ?? {}) };
  return Object.entries(row).filter(([k, spec]) => !hot.has(k) && INPUTS.has(spec?.type));
}

export function EntriesEditor({ model, path, ed }) {
  const id = useId();
  const spec = model.spec(path);
  const rows = model.entriesOf(path);
  const locked = ed.isLocked(path);
  const label = spec?.label ?? path;
  return (
    <div role="group" aria-label={label} className={cx("csf", "csf--rows", locked && "csf--locked")}>
      {/* The same head as the other lists: the name, the GM's mark, the lock beside it. */}
      <div className="csf__l">
        <span id={`${id}-l`} tabIndex={-1}>
          {label}
        </span>
        {locked && <LockedChip />}
        <LockButton ed={ed} lockKey={path} label={label} />
      </div>
      {rows.length > 0 && (
        <ul className="cs__rowsedit cs__entriesedit">
          {rows.map((r) => {
            const name = rowName(r);
            const columns = rowInputs(model.definition, path, r.kind ?? r.entry?.kind);
            const titleOf = (key, col) => (key === "qty" ? "Quantity" : (col?.label ?? capitalise(key)));
            const problems = problemsFor(ed.problems ?? [], `entries.${r.id}`).map((p) => {
              const key = p.path.slice(`entries.${r.id}.`.length);
              const col = columns.find(([k]) => k === key)?.[1];
              return `${col ? titleOf(key, col) : name} ${p.message}.`;
            });
            return (
              <li key={r.id} className={r.gone ? "gone" : undefined}>
                <div className="cs__cell cs__entryname">
                  <b>{name}</b>
                  {r.gone && (
                    <>
                      {" "}
                      <GoneChip />
                      <span className="from"> {goneText(r.gone)}</span>
                    </>
                  )}
                  {!r.gone && r.ref?.pack_name && <span className="from"> {r.ref.pack_name}</span>}
                </div>
                {columns.map(([key, col]) => {
                  const title = titleOf(key, col);
                  return (
                    <div key={key} className="cs__cell">
                      <span className="cs__cellt" aria-hidden="true">
                        {title}
                      </span>
                      <ValueControl
                        spec={col}
                        path={`${path}.${key}`}
                        value={r.fields?.[key] ?? col.default ?? null}
                        label={`${title}, ${name}`}
                        readOnly={locked}
                        scales={model.definition?.scales}
                        ed={ed}
                        onChange={(v) => ed.editEntry(r.id, key, v)}
                      />
                    </div>
                  );
                })}
                {!locked && (
                  <button
                    type="button"
                    className="linkish cs__rm"
                    aria-label={`Remove ${name} from ${label.toLowerCase()}`}
                    data-rowact={`remove-${path}`}
                    onClick={(e) => {
                      const next = rowPlace(e.currentTarget, `${id}-l`);
                      ed.removeEntry(r.id);
                      next();
                    }}
                  >
                    <Icon name="close" />
                    <span aria-hidden="true">Remove</span>
                  </button>
                )}
                {problems.length > 0 && (
                  <p className="form__err cs__err" role="alert">
                    <Icon name="warning" />
                    <span>{problems.join(" ")}</span>
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {!locked && ed.addFrom && (
        <div className="row-wrap">
          <Button variant="ghost" size="sm" aria-label={`${ADD_FROM_THE_LOADED_CONTENT}: ${label}`} onClick={() => ed.addFrom(path)}>
            <Icon name="add" />
            {ADD_FROM_THE_LOADED_CONTENT}
          </Button>
        </div>
      )}
    </div>
  );
}
