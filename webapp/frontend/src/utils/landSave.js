/**
 * What a form shows when a save lands (#1682).
 *
 * The answer to a save used to replace the whole form, which threw away
 * anything typed while it was on its way. A field that still holds what was
 * sent takes the server's value; a field changed since keeps what was typed,
 * and stays unsaved.
 *
 *   setForm((now) => landSave(now, sent, seed(updated)));
 *
 * `now` is the form as it is, `sent` the form as it was when the save started,
 * and `saved` the server's answer in the form's shape.
 */

const same = (a, b) => Object.is(a, b) || JSON.stringify(a) === JSON.stringify(b);

export function landSave(now, sent, saved) {
  const next = { ...saved };
  for (const key of Object.keys(now)) {
    if (!same(now[key], sent[key])) next[key] = now[key];
  }
  return next;
}

/**
 * What a save has to send: the fields of `body` that differ from `saved`, the
 * request the form would have made as it was loaded. Sending the rest as well
 * would put back whatever another GM changed since (#1633).
 */
export function changedFields(saved, body) {
  return Object.fromEntries(Object.entries(body).filter(([key, value]) => !same(value, saved[key])));
}

/** The same for a value with no fields of its own, such as a list saved whole. */
export const landWhole = (now, sent, saved) => (same(now, sent) ? saved : now);
