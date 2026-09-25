/**
 * What was erased from a played session (#118), for everyone who reads it
 * (#730, lane 4).
 *
 * When a former member's contributions are erased, the server appends a note
 * to each session they were in — "Contributions from a former member were
 * removed on 2026-09-02" — deliberately naming nobody. The old session page
 * showed them to every member; the rebuilt pages had no place for them until
 * the old page was deleted (7b's audit), so they sit here, under the recording's
 * state on Read and on Review. Not drawn: a departure, recorded in 7b.
 *
 * Nothing at all when nothing was erased.
 */

import { Banner } from "../../ui/index.js";

const sentence = (t) => {
  const s = String(t ?? "").trim();
  return !s || /[.!?]$/.test(s) ? s : `${s}.`;
};

export default function ErasureNotes({ notes }) {
  const list = (Array.isArray(notes) ? notes : []).map((n) => sentence(n?.note)).filter(Boolean);
  if (!list.length) return null;
  return (
    <Banner kind="quiet" icon="lock" className="sess-erased" title="Some of this session was erased">
      {list.length === 1 ? (
        list[0]
      ) : (
        <ul className="sess-erased__list">
          {list.map((line, i) => (
            <li key={i}>{line}</li>
          ))}
        </ul>
      )}
    </Banner>
  );
}
