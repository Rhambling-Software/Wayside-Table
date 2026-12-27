/**
 * What an add-on offers beside a refusal (#1143): `{ label, href }`, a link to
 * one of its pages ("See options").
 *
 * A refusal's sentence is drawn wherever the thing that was refused draws its
 * errors, which is some two hundred places. Rather than teach each one about
 * the link, the API client notes it here by its sentence, and the kit's
 * `InlineError` and `Banner` ask whether what they are about to say has one.
 */

const actions = new Map();
const LIMIT = 50;

const key = (text) => text.trim().replace(/[.!?…]+$/, "");

/** Only a path on this server: the add-on's link never leaves it. */
const ours = (href) => {
  if (typeof href !== "string" || !href.startsWith("/")) return false;
  try {
    return new URL(href, window.location.origin).origin === window.location.origin;
  } catch {
    return false;
  }
};

/** *sentence* whole, and not as a part of another one. */
const says = (text, sentence) => {
  for (let at = text.indexOf(sentence); at !== -1; at = text.indexOf(sentence, at + 1)) {
    const before = text.slice(0, at).trimEnd();
    const after = text.slice(at + sentence.length);
    if ((!before || /[.!?…:]$/.test(before)) && (!after.trim() || /^[.!?…]/.test(after))) return true;
  }
  return false;
};

export function noteRefusalAction(body) {
  const { detail, action } = body ?? {};
  if (typeof detail !== "string" || !key(detail)) return;
  if (!action?.label || !ours(action.href)) {
    actions.delete(key(detail)); // the same sentence, without a link now
    return;
  }
  if (actions.size >= LIMIT) actions.delete(actions.keys().next().value);
  actions.set(key(detail), { label: String(action.label), href: action.href });
}

/** The link that goes with what is being said, or null. */
export function refusalAction(children) {
  if (actions.size === 0) return null;
  const said = [children].flat(3).filter((part) => typeof part === "string").join("");
  for (const [sentence, action] of actions) if (says(said, sentence)) return action;
  return null;
}
