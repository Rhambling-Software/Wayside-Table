/**
 * Where the caret is in a textarea, in pixels from the textarea's own top-left
 * corner, as it is scrolled now (#1261). The `[[` menu opens there, under the
 * line being typed, instead of over the first lines of the page.
 *
 * A textarea cannot say where its caret is, so a hidden copy of it is laid
 * out with the same box, font and wrapping, holding the text up to the caret
 * and a marker after it; the marker's place is the caret's. Measured once per
 * call and taken away again.
 *
 * Returns `{ top, left, height }`, `height` being one line, or `null` where
 * nothing can be measured (no layout, as in a test).
 */

const COPIED = [
  "boxSizing",
  "width",
  "borderTopWidth",
  "borderRightWidth",
  "borderBottomWidth",
  "borderLeftWidth",
  "paddingTop",
  "paddingRight",
  "paddingBottom",
  "paddingLeft",
  "fontStyle",
  "fontVariant",
  "fontWeight",
  "fontStretch",
  "fontSize",
  "fontFamily",
  "lineHeight",
  "letterSpacing",
  "wordSpacing",
  "textAlign",
  "textTransform",
  "textIndent",
  "tabSize",
];

export function caretPoint(textarea, position) {
  const doc = textarea?.ownerDocument;
  const view = doc?.defaultView;
  if (!view || !textarea.offsetWidth) return null;
  const style = view.getComputedStyle(textarea);

  const mirror = doc.createElement("div");
  for (const p of COPIED) mirror.style[p] = style[p];
  Object.assign(mirror.style, {
    position: "absolute",
    visibility: "hidden",
    top: "0",
    left: "-9999px",
    height: "auto",
    overflow: "hidden",
    whiteSpace: "pre-wrap",
    overflowWrap: "break-word",
  });
  mirror.textContent = textarea.value.slice(0, position);
  const marker = doc.createElement("span");
  // Something after the caret, so a caret at the end of a line still has a box.
  marker.textContent = textarea.value.slice(position, position + 1) || ".";
  mirror.appendChild(marker);
  doc.body.appendChild(mirror);

  const line = parseFloat(style.lineHeight) || (parseFloat(style.fontSize) || 16) * 1.4;
  const point = {
    top: marker.offsetTop - textarea.scrollTop,
    left: marker.offsetLeft - textarea.scrollLeft,
    height: line,
  };
  mirror.remove();
  return point;
}
