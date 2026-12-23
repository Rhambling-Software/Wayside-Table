/**
 * What a number box holds, or what to type instead (#1678).
 *
 * An empty box is not a number. `parseInt("") || 1` turned one that had been
 * cleared to retype into "keep 1", and the next nightly run removed the rest.
 * So a box that doesn't hold a number the setting can take is an error on that
 * box, and nothing is sent.
 */

const PLAIN = /^[+-]?(\d+\.?\d*|\.\d+)$/;

function ask({ min, max, whole }) {
  const what = whole ? "Type a whole number" : "Type a number";
  if (min !== undefined && max !== undefined) return `${what} from ${min} to ${max}.`;
  if (min !== undefined) return `${what}, ${min} or more.`;
  return `${what}.`;
}

/**
 * @param {string|number|null|undefined} text what the box holds
 * @returns {{value: number}|{error: string}}
 */
export function readNumber(text, { min, max, whole = true } = {}) {
  const typed = String(text ?? "").trim();
  const value = PLAIN.test(typed) ? Number(typed) : NaN;
  const ok =
    Number.isFinite(value) &&
    (!whole || Number.isSafeInteger(value)) &&
    (min === undefined || value >= min) &&
    (max === undefined || value <= max);
  return ok ? { value } : { error: ask({ min, max, whole }) };
}

/**
 * Several boxes at once: `boxes` is `{key: [text, limits]}`. `errors` is null
 * when every box can be saved; `values` holds only the ones that can.
 */
export function readNumbers(boxes) {
  const values = {};
  const errors = {};
  for (const [key, [text, limits]] of Object.entries(boxes)) {
    const read = readNumber(text, limits);
    if (read.error) errors[key] = read.error;
    else values[key] = read.value;
  }
  return { values, errors: Object.keys(errors).length ? errors : null };
}
