/**
 * Do two addresses name the same service? A saved key or password is kept only
 * while they do (#1623), so a page can say what saving will do to it. The
 * server decides: `same_service_address` in `url_policy_service.py`.
 */
export function sameService(one, other) {
  const [a, b] = [one, other].map((text) => String(text ?? "").trim());
  if (a === b) return true;
  try {
    return new URL(a).origin === new URL(b).origin && new URL(a).origin !== "null";
  } catch {
    return false;
  }
}
