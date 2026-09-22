/** Join class names, dropping anything falsy. `cx("btn", primary && "btn--primary")`. */
export function cx(...parts) {
  return parts.filter(Boolean).join(" ");
}
