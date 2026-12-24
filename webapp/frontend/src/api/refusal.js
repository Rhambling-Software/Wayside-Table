/**
 * The sentence in a refusal, or null when the server sent none a person can
 * read (#1681).
 *
 * `detail` is a sentence when a route wrote the refusal. When the request
 * failed validation (a 422) it is a list, one item for each field. Used as a
 * message, that list was drawn as "[object Object]". A list gives one sentence
 * here: the validator's own where it was written for people, a sentence for a
 * plain length or number limit, and otherwise nothing, so that the page says
 * its own. The whole answer stays on `error.body` for a page that wants it.
 */

const LIMITS = {
  string_too_long: (ctx) => `use at most ${ctx.max_length} characters`,
  string_too_short: (ctx) => (ctx.min_length > 1 ? `use at least ${ctx.min_length} characters` : "enter something"),
  less_than_equal: (ctx) => `the highest is ${ctx.le}`,
  greater_than_equal: (ctx) => `the lowest is ${ctx.ge}`,
};

/** `["body", "display_name"]` is "Display name"; a place in a list has no name. */
function fieldName(loc) {
  const name = Array.isArray(loc) ? loc[loc.length - 1] : null;
  if (typeof name !== "string" || name === "body" || name === "query") return null;
  const words = name.replace(/_/g, " ").trim();
  return words ? words[0].toUpperCase() + words.slice(1) : null;
}

/** A validator's words: some are written for people, and some name our own fields. */
function forPeople(message) {
  return /^[\p{Lu}\d]/u.test(message) && !/\w_\w/.test(message) ? message : null;
}

function fromItem(item) {
  if (item?.type === "value_error") {
    return forPeople(String(item.msg ?? "").replace(/^Value error, /, ""));
  }
  const limit = LIMITS[item?.type];
  const name = fieldName(item?.loc);
  return limit && item.ctx && name ? `${name}: ${limit(item.ctx)}.` : null;
}

export function refusalText(detail) {
  if (typeof detail === "string") return detail.trim() ? detail : null;
  if (!Array.isArray(detail)) return null;
  for (const item of detail) {
    const said = fromItem(item);
    if (said) return said;
  }
  return null;
}
