/**
 * Pronoun sets as the app writes them (#1376). The backend's
 * `app/names/pronouns.py` holds the same sets; a set someone types is held in
 * all five forms and written `xe/xem/xyr/xyrs/xemself`.
 */

/** The quick picks: the common sets, written as their usual short labels. */
export const QUICK_PRONOUNS = ["she/her", "he/him", "they/them", "she/they", "he/they", "he/she"];

/** The five forms, in order, with "they" as the example of each. */
export const FIVE_FORMS = [
  { key: "subject", label: "They", example: "xe" },
  { key: "object", label: "Them", example: "xem" },
  { key: "determiner", label: "Their", example: "xyr" },
  { key: "possessive", label: "Theirs", example: "xyrs" },
  { key: "reflexive", label: "Themselves", example: "xemself" },
];

/** The opt-in neopronoun sets a campaign's mix can switch on. */
export const NEOPRONOUNS = [
  { key: "xe", label: "xe/xem/xyr/xyrs/xemself" },
  { key: "ze", label: "ze/hir/hir/hirs/hirself" },
  { key: "fae", label: "fae/faer/faer/faers/faerself" },
];

/** Five forms as one Pronouns value: trimmed, lower case, joined by "/". */
export function joinForms(forms) {
  return forms.map((f) => f.trim().toLowerCase()).join("/");
}
