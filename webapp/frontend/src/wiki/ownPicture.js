/**
 * Which pictures member text may draw (#1138, D297).
 *
 * A page's words are any member's. A picture whose address is an outside
 * server's would be fetched by every reader's browser as the page opens (who
 * opened it, when, from where), so text draws a picture only when it is one
 * this app stores, by one of these addresses and no other: same-origin, no
 * host, no scheme, no `..`. Anything else is a link (`outsidePictureHref`) or
 * the characters typed. One rule, used by every place that draws a picture
 * from text or from a stored address, so the places cannot drift apart.
 *
 * `\w` and `-` hold no `.`, `/`, `%` or space, so an address cannot climb out
 * of its path or smuggle a second one. The match is case-sensitive and
 * anchored at both ends.
 */

const OWN_PICTURES = [
  // An upload: a page's attachment or a handout (`loreFileUrl`).
  /^\/api\/campaigns\/[\w-]+\/files\/[\w-]+$/,
  // A page's own picture, with the version the server put on it.
  /^\/api\/campaigns\/[\w-]+\/lore\/[\w-]+\/image(\?v=[\w.-]+)?$/,
];

/** Whether `src` is an address of a picture this app stores. */
export function isOwnPicture(src) {
  return typeof src === "string" && OWN_PICTURES.some((re) => re.test(src));
}

/**
 * Where a picture that is not ours may be followed to, as a link: an
 * `http(s)` address as typed, or `//host/…` read as `https://host/…`. `null`
 * for anything else (a path of ours that is not a picture, `data:`,
 * `javascript:`), which stays the characters typed.
 */
export function outsidePictureHref(src) {
  if (typeof src !== "string" || /\s/.test(src)) return null;
  if (/^https?:\/\/[^/]/i.test(src)) return src;
  if (/^\/\/[^/\\]/.test(src)) return `https:${src}`;
  return null;
}
