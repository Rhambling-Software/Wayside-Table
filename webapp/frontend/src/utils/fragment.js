/**
 * The id an address's fragment names: "#the-coast%20road" is "the-coast road".
 * A stray % is no escape and can't be read as one, so the text is taken as it
 * stands; it must not cost anyone the page (#1764).
 */
export function fragmentId(hash) {
  const raw = (hash || "").replace(/^#/, "");
  try {
    return decodeURIComponent(raw);
  } catch {
    return raw;
  }
}
