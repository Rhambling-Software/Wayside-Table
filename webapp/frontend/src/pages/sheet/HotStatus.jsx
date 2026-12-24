/**
 * What the hot half just became, said once (#1754, WCAG 4.1.3): "Hit Points 23
 * of 45. Frightened 2." A press at the table changes a figure somewhere else on
 * the page, and so does the GM's or the rest of the party's, so a reader who
 * cannot see it is told here, politely, and nowhere else.
 */

import { useState } from "react";
import { conditionsOf } from "./Hot.jsx";
import { currentOf } from "./hot.js";

/** Past this many at once (a night's rest), the rest are counted. */
const SAID_AT_ONCE = 4;

/** The hot half as `{key: {raw, text}}`; `raw` is what tells a change. */
export function hotFigures(model) {
  const out = {};
  for (const [path, spec] of model.specs) {
    if (spec?.type !== "resource" || model.absent.has(path)) continue;
    const kept = model.resources?.[path];
    const max = model.value(`${path}.max`) ?? spec.max;
    const now = currentOf(kept, max);
    if (now === null || now === undefined) continue;
    const temp = kept && typeof kept === "object" && kept.temp ? `, ${kept.temp} temporary` : "";
    out[path] = {
      raw: JSON.stringify(kept ?? null),
      text: `${model.label(path)} ${now}${typeof max === "number" ? ` of ${max}` : ""}${temp}`,
    };
  }
  for (const c of conditionsOf(model)) {
    const value = c.value === null ? "" : ` ${c.value}`;
    const until = c.until ? ` until ${c.until}` : "";
    out[`conditions.${c.slug}`] = { raw: `${value}${until}`, text: `${c.name}${value}${until}`, gone: `${c.name} removed` };
  }
  return out;
}

/** What to say when *was* became *now*, or "" when no figure moved. */
export function hotChanges(was, now) {
  const said = [];
  for (const [key, figure] of Object.entries(now)) if (was[key]?.raw !== figure.raw) said.push(figure.text);
  for (const [key, figure] of Object.entries(was)) if (!(key in now) && figure.gone) said.push(figure.gone);
  const more = said.length - SAID_AT_ONCE;
  if (more > 1) said.splice(SAID_AT_ONCE, more, `${more} more changes`);
  return said.map((s) => `${s}.`).join(" ");
}

export function HotStatus({ model }) {
  const now = hotFigures(model);
  const [was, setWas] = useState(now);
  const [said, setSaid] = useState("");
  const moved = hotChanges(was, now);
  if (moved) {
    setWas(now);
    setSaid(moved);
  }
  return (
    <p className="sr-only" role="status">
      {said}
    </p>
  );
}
